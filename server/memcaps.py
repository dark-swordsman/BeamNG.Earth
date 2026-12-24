"""Fork experiment: one memory limit divided among the caches of every server process, so they never fill past it
(prevention, where memwatch.py drops full caches after the fact and they fill again).

The interface (a cache's owner needs only these):
  cap(name)             the bytes cache `name` (CACHES) may hold in THIS process, or None: no cap from here, keep the
                        cache's own bound. Read it where the cache evicts (cheap: one dict lookup once worked out).
  hit(name), miss(name) counted for the debug log (BNGE_CACHE_LOG_S); no-ops without it.
  track(name, fn)       fn() -> the bytes held now: for the same log.

BNGE_MEM_CAPS=1       caps from the server's limit (budget.LIMIT_MB) and its processes (publish: earthd, before the
                      workers start). Off (the default): cap() is None.
BNGE_MEM_CAP_MB=...   "plans=48,dem=64": those caches' caps in MB in every process, whether or not the other is on.
BNGE_MEM_ADMIT=1      a far job starts only where its room is there (admit_mb, pools.RespawningPool._open).
BNGE_CACHE_LOG_S=s    a log line per process every s: each cache's MB held, its cap, hits and misses since the last.

BNGE_SHED_MORE=1      more caches answer a memory shed: the merged plan sets and the sea rasters in every process, the
                      photos in the server's own (register_sheds).

Caps change what is kept, never what is made. The tables below are first guesses from one snapshot of a cold downtown
drive (docs/research/server-ram-06-bounds.md): not tuned."""
import json
import logging
import os
import threading
import time

ON = os.environ.get("BNGE_MEM_CAPS", "") == "1"
ADMIT = os.environ.get("BNGE_MEM_ADMIT", "") == "1"
LAYOUT_ENV = "BNGE_MEM_LAYOUT"      # {role: processes} (publish), inherited by the workers

CACHES = ("mapdata", "cip", "dem", "plans", "chunks", "photo", "sea")
# A role's processes: pool name -> role (pools._named_init); the server's own process is "main".
ROLES = {"block": "block", "photo": "photo", "far tile": "far", "road tile": "road", "far building": "farbld",
         "late": "late", "fast pre-cache": "road"}
# MB a process holds beside these caches while it works (its start 108 MB; the snapshot's rest, objects, native memory
# and freed memory not given back, was ~470 a process).
WORK_MB = {"main": 900, "block": 550, "road": 550, "far": 400, "farbld": 400, "late": 400, "photo": 300}
HEADROOM = 0.08                     # of the limit, left for the jobs' peaks
WEIGHT = {"main": 1.0, "block": 1.2, "road": 1.4, "far": 1.0, "farbld": 0.7, "late": 0.8, "photo": 0.5}
# Each role's part of its process's cache room (each row adds up to 100)
SHARES = {
    "main": dict(mapdata=35, cip=5, dem=15, plans=5, chunks=0, photo=35, sea=5),
    "block": dict(mapdata=35, cip=10, dem=20, plans=15, chunks=10, photo=5, sea=5),
    "road": dict(mapdata=48, cip=12, dem=15, plans=20, chunks=0, photo=0, sea=5),
    "far": dict(mapdata=35, cip=10, dem=30, plans=10, chunks=0, photo=10, sea=5),
    "farbld": dict(mapdata=60, cip=10, dem=25, plans=5, chunks=0, photo=0, sea=0),
    "late": dict(mapdata=48, cip=12, dem=15, plans=20, chunks=0, photo=0, sea=5),
    "photo": dict(mapdata=30, cip=5, dem=20, plans=0, chunks=0, photo=40, sea=5),
}
# MB under which a cache no longer holds what one job reads: never less, whatever the limit
FLOOR_MB = dict(mapdata=96, cip=16, dem=24, plans=24, chunks=64, photo=12, sea=10)
# MB a job of a held pool may add before the next look at the server's memory (admit_mb)
JOB_MB = {"far tile": 300, "far building": 300}
ADMIT_FRESH_S = 15.0                # s a started job's MB is still set aside: memwatch looks every 5 s

log = logging.getLogger("earthd.memcaps")
role = "main"
_caps = None
_lock = threading.Lock()
_hits, _misses, _sizes = {}, {}, {}


def _overrides(text=None):
    out = {}
    for part in (os.environ.get("BNGE_MEM_CAP_MB", "") if text is None else text).split(","):
        name, _, v = part.partition("=")
        try:
            if name.strip() in CACHES and float(v) > 0:
                out[name.strip()] = int(float(v) * 2 ** 20)
        except ValueError:
            pass                    # (malformed: ignored, the cache's own bound stays)
    return out


def plan(limit_mb, layout):
    """{role: {cache: bytes}} for a limit in MB and {role: processes}, and the MB they add up to with everything else
    the processes hold: over limit_mb when the floors do not fit (too many processes for the limit). Pure."""
    procs = {r: int(n) for r, n in layout.items() if n and r in SHARES}
    base = sum(WORK_MB[r] * n for r, n in procs.items()) + HEADROOM * limit_mb
    room = max(0.0, limit_mb - base)
    weights = sum(WEIGHT[r] * n for r, n in procs.items()) or 1.0
    out, total = {}, base
    for r, n in procs.items():
        mine = room * WEIGHT[r] / weights
        out[r] = {c: int(max(FLOOR_MB[c] if s else 0, mine * s / 100.0) * 2 ** 20) for c, s in SHARES[r].items()}
        total += n * sum(out[r].values()) / 2 ** 20
    return out, total


def publish(layout, limit_mb):
    """(the server's own process, before a worker starts) The processes this run has; logs the division."""
    if not ON or not limit_mb:
        return
    global _caps
    os.environ[LAYOUT_ENV] = json.dumps(layout, sort_keys=True)
    _caps = None
    got, total = plan(limit_mb, layout)
    for r in sorted(got):
        log.info("memory caps: %s x%d: %s MB", r, layout[r],
                 ", ".join(f"{c} {b / 2 ** 20:.0f}" for c, b in got[r].items() if b))
    log.log(logging.WARNING if total > limit_mb else logging.INFO,
            "memory caps: %.0f MB planned of %.0f%s", total, limit_mb,
            ": too many processes for this limit, the caches at their floors" if total > limit_mb else "")


def set_role(pool_name):
    """(a worker's start) The pool this process serves."""
    global role, _caps
    role, _caps = ROLES.get(pool_name, "late"), None


def _work_out():
    caps = {}
    if ON:
        try:
            layout = json.loads(os.environ.get(LAYOUT_ENV) or "{}")
        except ValueError:
            layout = {}
        import budget
        limit = budget.LIMIT_MB or budget.limit_mb()
        if layout and limit:
            caps = dict(plan(limit, {**layout, role: max(1, layout.get(role, 0))})[0].get(role, {}))
            caps = {c: b for c, b in caps.items() if b}
    caps.update(_overrides())
    return caps


def cap(name):
    """The bytes cache name may hold in this process, or None (its own bound alone)."""
    global _caps
    got = _caps
    if got is None:
        got = _caps = _work_out()
    return got.get(name)


def held_bytes(*objs):
    """The private bytes of the numpy arrays in objs (arrays, tuples, lists, dicts, objects of them), each once,
    counted by what it keeps alive (a view: its whole base). A memory-mapped file's array counts 0: its pages are the
    system's file cache, shared by every process and dropped at need."""
    import mmap
    import numpy as np
    seen, n, stack = set(), 0, list(objs)
    while stack:
        o = stack.pop()
        if isinstance(o, np.ndarray):
            while isinstance(o.base, np.ndarray):
                o = o.base
            if id(o) in seen or isinstance(o.base, mmap.mmap):
                continue
            seen.add(id(o))
            n += o.nbytes
        elif isinstance(o, (tuple, list)):
            stack.extend(o)
        elif isinstance(o, dict):
            stack.extend(list(o.values()))
        elif hasattr(o, "__dict__"):
            stack.extend(list(vars(o).values()))
        elif hasattr(type(o), "__slots__"):
            stack.extend(getattr(o, s, None) for s in type(o).__slots__)
    return n


SHED_MORE = os.environ.get("BNGE_SHED_MORE", "") == "1"


def register_sheds(sea=None, photos=None):
    """(BNGE_SHED_MORE) What a memory shed drops besides the caches registered before: the merged plan sets, sea's
    rasters that are on disk (SeaCarver.clear_memory), photos() -> [Imagery]'s tiles."""
    if not SHED_MORE:
        return
    import budget
    import grading
    budget.register_shed(grading.clear_plan_sets)
    if sea is not None:
        budget.register_shed(sea.clear_memory)
    if photos is not None:
        budget.register_shed(lambda: [im.clear_memory() for im in photos()])


# --- the debug log -----------------------------------------------------------------------------------------------------
def _log_s():
    try:
        return max(0.0, float(os.environ.get("BNGE_CACHE_LOG_S", "") or 0))
    except ValueError:
        return 0.0


LOG_S = _log_s()


def hit(name, n=1):
    if LOG_S:
        _hits[name] = _hits.get(name, 0) + n        # (unlocked: a count lost now and then, in a debug log)


def miss(name, n=1):
    if LOG_S:
        _misses[name] = _misses.get(name, 0) + n


def track(name, fn):
    """fn() -> bytes held by one cache of name (several add up; a method is held weakly: its object may go)."""
    if LOG_S:
        import weakref
        with _lock:
            _sizes.setdefault(name, []).append(weakref.WeakMethod(fn) if hasattr(fn, "__self__") else lambda: fn)


def line():
    """The log line now, the counts started again."""
    parts = []
    with _lock:
        sizes = {n: [g for g in (r() for r in rs) if g is not None] for n, rs in _sizes.items()}
    for name in sorted({*sizes, *_hits, *_misses}):
        try:
            held = f"{sum(g() for g in sizes[name]) / 2 ** 20:.0f}" if name in sizes else "?"
        except Exception:           # (changed while it was summed)
            held = "?"
        c = cap(name)
        h, m = _hits.pop(name, 0), _misses.pop(name, 0)
        parts.append(f"{name} {held}/{'-' if c is None else f'{c / 2 ** 20:.0f}'} MB, {h} hits {m} misses")
    import budget
    parts.append(f"{budget.trims} trims {budget.trim_s:.2f} s")
    return f"cache stats: {role} pid {os.getpid()}: " + "; ".join(parts)


def start_log():
    """The log's thread (every process's start), with BNGE_CACHE_LOG_S."""
    if not LOG_S:
        return

    import layerstats

    def loop():
        while True:
            time.sleep(LOG_S)
            log.info("%s", line())
            layerstats.write()      # (BNGE_MAP_STATS: the map layers' loads, by layer and step)
    threading.Thread(target=loop, daemon=True, name="cache-stats").start()


# --- admission -----------------------------------------------------------------------------------------------------------
_started = []                       # [(when, MB)] of the held pools' jobs started lately (under pools._L)


def admit(pool_name, now, room_mb):
    """(under pools._L) May a job of pool_name start, room_mb left under the limit at memwatch's last look (None: no
    limit)? The MB of the jobs started since then is taken off first."""
    if not ADMIT or room_mb is None:
        return True
    _started[:] = [s for s in _started if now - s[0] < ADMIT_FRESH_S]
    return room_mb - sum(mb for _, mb in _started) >= JOB_MB.get(pool_name, 0)


def admitted(pool_name, now):
    """(under pools._L) A job of pool_name started."""
    if ADMIT and pool_name in JOB_MB:
        _started.append((now, JOB_MB[pool_name]))
