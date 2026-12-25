"""BNGE_CHAIN_SHARE (fork experiment, off): a bridge or tunnel chain solved by one process of the run, read by the others.

Every process that plans cells solves their tunnel chains, and both road processes solve the tunnels and bridges of the
tiles they build: the same chains, up to four times over (downtown Chicago, cold: 240 of a run's 1,195 CPU-s were chain
solves, spread over two block and two road processes). A whole chain's solve is published in the run's plans folder and
taken in by the next store that would solve it, as roads.BridgeProfiles._adopt takes a chain from another store.

Shared: whole chains, read complete (no fault, no lidar rule), in their own region's store, with a known ground
(roads.BridgeProfiles.share: the ChainStore's tag of the elevation it was given). The key is the content the solve starts
from: the region, the settings below, the chain's parts, and every line, spec and limit loaded with them, in order. The
rest of what it reads (elevation, water, plans of the cells round it) is the run's own, as for the plans kept beside it.
Nothing outlives the run's folder (plancache.prune). No pickle: JSON and raw arrays.

BNGE_CHAIN_SHARE=1: on. =check: solves as always, compares with what is kept and logs a difference."""
import hashlib
import json
import logging
import os
import struct
import threading
import time

import numpy as np

import xproc

log = logging.getLogger("earthd.chainshare")

MODE = os.environ.get("BNGE_CHAIN_SHARE", "").strip().lower()
ON = MODE in ("1", "on", "check")
CHECK = MODE == "check"
FORMAT = 1
MAGIC = b"BNGC\x01"
WAIT_S = 20.0           # s a thread holding no claim waits for another process's solve of the chain ...
HELD_WAIT_S = 3.0       # ... and one that holds one (a cell's plans): that process may be waiting for it
VERSIONS_S = 2.0        # s between two reads of the map data's versions
stats = {"taken": 0, "kept": 0, "solved": 0, "differ": 0, "solve_s": 0.0}
_lock = threading.Lock()
SAY_S = 20.0            # s between two lines of the counts in the log
_said = [time.monotonic(), None]


def _say():
    now, line = time.monotonic(), None
    with _lock:
        if now - _said[0] >= SAY_S and stats != _said[1]:
            _said[:] = [now, dict(stats)]
            line = "chains: %d taken from another process, %d solved here in %.1f CPU s, %d kept, %d differ" % (
                stats["taken"], stats["solved"], stats["solve_s"], stats["kept"], stats["differ"])
    if line:
        log.info(line)


class Unshared(TypeError):
    """A value the file has no form for: the chain is not shared."""


def _enc(v, arrays):
    if v is None or type(v) in (bool, str):
        return v
    if type(v) is int:
        return {"i": str(v)}
    if type(v) is float:
        return {"f": v.hex()}
    if type(v) is np.ndarray:
        if v.dtype.hasobject or v.dtype.names:
            raise Unshared(v.dtype)
        arrays.append(np.ascontiguousarray(v).reshape(v.shape))
        return {"a": len(arrays) - 1, "d": v.dtype.str, "s": list(v.shape)}
    if isinstance(v, np.generic):
        return {"n": v.dtype.str, "b": v.tobytes().hex()}
    if type(v) in (list, tuple, set, frozenset):
        items = sorted(v, key=repr) if type(v) in (set, frozenset) else v
        return {type(v).__name__: [_enc(x, arrays) for x in items]}
    if type(v) is dict:
        return {"dict": [[_enc(k, arrays), _enc(x, arrays)] for k, x in v.items()]}
    raise Unshared(type(v))


_SEQ = {"list": list, "tuple": tuple, "set": set, "frozenset": frozenset}


def _dec(v, arrays):
    if v is None or type(v) in (bool, str):
        return v
    if "i" in v:
        return int(v["i"])
    if "f" in v:
        return float.fromhex(v["f"])
    if "a" in v:
        return arrays[v["a"]]
    if "n" in v:
        return np.frombuffer(bytes.fromhex(v["b"]), np.dtype(v["n"]))[0]
    if "dict" in v:
        return {_dec(k, arrays): _dec(x, arrays) for k, x in v["dict"]}
    (name, items), = v.items()
    return _SEQ[name](_dec(x, arrays) for x in items)


def dumps(v):
    """v (None, bool, str, int, float, numpy scalars and arrays, list, tuple, set, dict of them) as bytes; the same v
    comes back from loads, types and bits. Unshared for anything else."""
    arrays = []
    tree = _enc(v, arrays)
    head = json.dumps({"t": tree, "a": [[a.dtype.str, list(a.shape)] for a in arrays]}).encode("utf-8")
    body = b"".join([struct.pack("<I", len(head)), head] + [a.tobytes() for a in arrays])
    return MAGIC + hashlib.sha256(body).digest() + body


def loads(b):
    """dumps' v, or ValueError (damaged, cut short)."""
    n = len(MAGIC)
    if b[:n] != MAGIC or hashlib.sha256(b[n + 32:]).digest() != b[n:n + 32]:
        raise ValueError("chain file damaged")
    body = b[n + 32:]
    m, = struct.unpack_from("<I", body)
    head = json.loads(body[4:4 + m])
    at, arrays = 4 + m, []
    for d, shape in head["a"]:
        dt, k = np.dtype(d), int(np.prod(shape, dtype=np.int64))
        arrays.append(np.frombuffer(body, dt, k, at).reshape(shape).copy())
        at += k * dt.itemsize
    return _dec(head["t"], arrays)


def _feed(h, v):
    """v's content into the hash h, unambiguously (types, lengths and bits); any other object by its repr (roads.Spec)."""
    if isinstance(v, np.ndarray):
        if v.dtype.hasobject:
            raise Unshared(v.dtype)
        h.update(f"A{v.dtype.str}{v.shape}".encode())
        h.update(np.ascontiguousarray(v).tobytes())
    elif type(v) is float:
        h.update(b"F" + struct.pack("<d", v))
    elif type(v) in (list, tuple):
        h.update(f"L{len(v)}:".encode())
        for x in v:
            _feed(h, x)
    elif type(v) is dict:
        h.update(f"D{len(v)}:".encode())
        for k, x in v.items():
            _feed(h, k)
            _feed(h, x)
    else:
        s = repr(v)
        if " at 0x" in s:       # (an object without a repr of its content)
            raise Unshared(type(v))
        s = f"{type(v).__name__}{s}"
        h.update(f"R{len(s)}:{s}".encode())


_versions = [None, -1e9, None]      # (the map data, when read, its versions' tag)


def folder(md, cache_dir=None):
    """The run's folder of shared chains under the map data's versions now, or None outside a server run."""
    import plancache
    import revisit
    run, root = os.environ.get("BNGE_PLAN_RUN"), cache_dir or revisit.CACHE_DIR
    if not run or not root:             # (plancache.RUN_ENV, by its name: test_plan_neutral)
        return None
    with _lock:
        if _versions[0] is not md or time.monotonic() - _versions[1] > VERSIONS_S:
            v = md.versions() if md is not None and hasattr(md, "versions") else None
            _versions[:] = [md, time.monotonic(), plancache.versions_tag(v)]
        tag = _versions[2]
    return os.path.join(plancache.frames_dir(os.path.join(root, "plans", run)), f"chains{FORMAT}.v{tag}")


def key_of(prof, comp, pool, ground):
    """The content key of the solve of chain comp in store prof."""
    h = hashlib.sha256()
    _feed(h, [FORMAT, type(prof).__name__, prof.share[0], prof.region, list(comp),
              [getattr(prof, n, None) is not None for n in ("wet", "water", "raw", "ends", "stage", "infra_fn", "water_fn")],
              pool])
    # (the ground: thousands of roads, the same lists from the cells' entries for every chain (_cell_entries, not to be
    # changed): each hashed once. What loading the cells noted beside them (_maxh by road id, the others by the road's
    # ground key) in the ground's order, which is in the key itself)
    kept = prof.__dict__.setdefault("_share_digests", {})
    seen = {k[0] for k in pool}
    with prof.lock:
        maxh, gcls, ghw, hw = (prof.__dict__.get(n) or {} for n in ("_maxh", "_gcls", "_ghw", "_hw"))
        side = [[maxh.get(str(k[0])) for k in pool], [maxh.get(str(k[0])) for k in ground if k[0] not in seen],
                [(gcls.get(k), ghw.get(k), hw.get(k)) for k in ground]]
    rows = []
    for k, v in ground.items():
        got = kept.get(k)
        if got is None or got[0] is not v:
            one = hashlib.sha256()
            _feed(one, [k, v])
            got = kept[k] = (v, one.digest())
        rows.append(got[1])
    h.update(b"G%d:" % len(rows) + b"".join(rows))
    s = repr(side)
    if " at 0x" in s:
        raise Unshared("side")
    h.update(s.encode())
    return h.hexdigest()


def usable(prof, comp, block, owner):
    """May this solve be shared: a whole chain in its own region's store, on a known ground, today's plain solve (no
    shape, joint profile or structure record goes with it)?"""
    import roadshape
    import roadsys
    import structures
    share = getattr(prof, "share", None)
    if (not ON or share is None or share[0] is None or block is not None or not comp
            or (owner is not None and owner is not prof) or getattr(prof, "region", None) is None):
        return False
    return not (roadshape.PROFILE or roadshape.DECKS or roadsys.HEIGHTS or structures.SHADOW)


def pack(prof, comp):
    """What goes with chain comp's solve in store prof (roads.BridgeProfiles._adopt's take), under prof.lock."""
    ck = min(comp)
    depth, pins = prof.__dict__.get("depth", {}), prof.__dict__.get("_pins", {})
    pids = [prof._part_id(k) for k in comp] if pins else []
    out = {"done": [], "truss": prof.trusses.get(ck), "tpiers": prof.piers.get(("truss", ck)),
           "extra": prof._adopt_extra(comp), "pins": {p: pins[p] for p in pids if p in pins}}
    for k in comp:
        _spec, xy, z, lon = prof.done[k]
        if type(xy) is not np.ndarray or type(z) is not np.ndarray:
            raise Unshared("a shaped part")
        out["done"].append((k, xy, z, lon, prof.piers.get(k), depth.get(k)))
    return out


def take(prof, got, comp, pool):
    """Pack got into store prof (the chain's own region: the same frame). False when a part of it is there already."""
    if [r[0] for r in got["done"]] != list(comp):
        return False
    ck = min(comp)
    with prof.lock:
        if any(k in prof.done for k in comp) or ck in prof.trusses:
            return False
        for k, xy, z, lon, piers, depth in got["done"]:
            if piers is not None:
                prof.piers[k] = piers
            if depth is not None:
                prof.__dict__.setdefault("depth", {})[k] = depth
            prof.done[k] = (pool[k][0], xy, z, lon)
        if got["truss"] is not None:
            prof.trusses[ck] = got["truss"]
        if got["tpiers"] is not None:
            prof.piers[("truss", ck)] = got["tpiers"]
        for p, v in got["pins"].items():
            prof._pins.setdefault(p, v)
        prof._adopt_take(got["extra"])
    return True


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


class Job:
    """One chain's share: begin (taken, or solve it here), then done (kept when it may be)."""

    def __init__(self, prof, comp, pool, ground):
        self.prof, self.comp, self.pool, self.held, self.path = prof, list(comp), pool, False, None
        self.old, self.t0 = None, 0.0
        root = folder(prof.share[1])
        if root is None:
            return
        name = key_of(prof, comp, pool, ground)
        self.path = os.path.join(root, name[:2], name + ".chain")

    def load(self):
        b = _read(self.path)
        if b is None:
            return None
        try:
            return loads(b)
        except (ValueError, KeyError, TypeError, struct.error) as e:
            log.debug("%s: %s", self.path, e)
            return None

    def begin(self):
        """True: the chain is in the store now."""
        if self.path is None:
            return False
        if CHECK:
            self.old, self.t0 = _read(self.path), time.thread_time()
            return False
        got, self.held = xproc.once(self.path + ".lock", self.load,
                                    WAIT_S if xproc.holds_none() else HELD_WAIT_S)
        if got is not None and take(self.prof, got, self.comp, self.pool):
            with _lock:
                stats["taken"] += 1
            return True
        self.t0 = time.thread_time()
        return False

    def done(self, whole):
        """The solve is over; whole: every part of it published just now by this solve, read complete."""
        if self.path is None:
            return
        with _lock:
            stats["solved"] += 1
            stats["solve_s"] += time.thread_time() - self.t0
        if not whole:
            return
        try:
            with self.prof.lock:
                b = dumps(pack(self.prof, self.comp))
        except (Unshared, KeyError) as e:
            log.debug("chain %s not shared: %s", self.comp[0], e)
            return
        if self.old is not None:
            if self.old != b:
                with _lock:
                    stats["differ"] += 1
                log.warning("chain %s (%d parts) of %s: another process solved it otherwise", self.comp[0],
                            len(self.comp), type(self.prof).__name__)
            return
        tmp = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(b)
            os.replace(tmp, self.path)
            with _lock:
                stats["kept"] += 1
        except OSError as e:
            log.debug("chain %s not kept: %s", self.comp[0], e)

    def end(self):
        _say()
        if self.held:
            self.held = False
            xproc.release(self.path + ".lock")
