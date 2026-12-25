"""Fork experiment: one memory limit divided among the caches of every server process, so they never fill past it
(prevention, where memwatch.py drops full caches after the fact and they fill again).

The interface (a cache's owner needs only these):
  cap(name)             the bytes cache `name` (CACHES) may hold in THIS process, or None: no cap from here, keep the
                        cache's own bound. Read it where the cache evicts (cheap: one dict lookup once worked out).
  hit(name), miss(name) counted for the debug log (BNGE_CACHE_LOG_S); no-ops without it.
  track(name, fn)       fn() -> the bytes held now: for the same log.

BNGE_MEM_CAPS=1       caps from the server's limit (budget.LIMIT_MB) and its processes (publish: earthd, before the
                      workers start). Off (the default): cap() is None.
BNGE_MEM_CAP_MB=...   "plans=48,dem=64": those caches' caps in MB in every process, whether or not the other is on;
                      "block.mapdata=192": in that kind of process (ROLES) alone, before one for every process. With
                      BNGE_MEM_CAPS the rest is divided round them.
BNGE_MEM_ADMIT=1      a far job starts only where its room is there (admit_mb, pools.RespawningPool._open).
BNGE_CACHE_LOG_S=s    a log line per process every s: each cache's MB held, its cap, hits and misses since the last.

BNGE_SHED_MORE=1      more caches answer a memory shed: the merged plan sets and the sea rasters in every process, the
                      photos in the server's own (register_sheds).

Caps change what is kept, never what is made. The tables below come from four runs of one cold drive, one run each
(docs/research/server-ram-06-bounds.md); what is by hand says so."""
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
# MB a process holds beside these caches while it works: about the 90th percentile of anon + swap less the caches held, in
# two 8 GB runs of one cold drive (docs/research/server-ram-06-bounds.md); photo a guess (no such process ran).
WORK_MB = {"main": 1350, "block": 950, "road": 700, "far": 350, "farbld": 330, "late": 350, "photo": 300}
# (BNGE_WORK_MB=main:900,block:700,...: others, measured with the switches that make a process smaller, so that a layout
# is not held to what it needed before them; off: the table)
for _part in (os.environ.get("BNGE_WORK_MB") or "").split(","):
    _r, _, _n = _part.strip().partition(":")
    if _r in WORK_MB and _n.isdigit() and int(_n) > 0:
        WORK_MB[_r] = int(_n)
HEADROOM = 0.08                     # of the limit, left for the jobs' peaks
# MB each cache but the map layers gets first (0: that process has none), by what a miss costs: the cell archive hardly
# ever hits at any size; elevation (~0.6 ms a miss) and plan sets (~16 ms) hit 93-98 % at ~30 MB in block and road
# processes. chunks: its own least (320 chunks, 40 MB) with room to spare.
SMALL_MB = {
    "main": dict(cip=8, dem=32, plans=24, chunks=0, photo=16, sea=8),
    "block": dict(cip=8, dem=32, plans=32, chunks=64, photo=16, sea=8),
    "road": dict(cip=8, dem=32, plans=40, chunks=0, photo=0, sea=8),
    "far": dict(cip=8, dem=32, plans=24, chunks=0, photo=16, sea=8),
    "farbld": dict(cip=8, dem=32, plans=8, chunks=0, photo=0, sea=0),
    "late": dict(cip=8, dem=32, plans=40, chunks=0, photo=0, sea=8),
    "photo": dict(cip=8, dem=32, plans=0, chunks=0, photo=48, sea=8),
}
# ... and grows to, with room left once every process has MAP_WANT_MB (more than this gained little)
SMALL_WANT_MB = dict(cip=32, dem=64, plans=64, chunks=64, photo=64, sea=32)
# The map layers (a miss: 38-72 ms of decoding) share the rest: at least MAP_FLOOR_MB, at most MAP_WANT_MB (what they
# hold uncapped), each process by its kind's MAP_VALUE: from the misses the 96 MB cap added over the uncapped run
# (block ~6.5 a MB, main ~3.8, far building ~2.2, far ~1.9). road by hand: its count hardly rose, but its hit rate fell
# from 83 to 61 % and the player waits for its tiles. main lowered by hand: its jobs are not waited for as a block is.
# The block processes have the first claim: over half of the extra decoding at 8 GB was theirs at 96 MB.
MAP_FLOOR_MB = {"main": 96, "block": 192, "road": 96, "far": 96, "farbld": 96, "late": 96, "photo": 96}
MAP_WANT_MB = 384
MAP_VALUE = {"main": 1.0, "block": 3.0, "road": 2.5, "far": 1.0, "farbld": 1.0, "late": 0.7, "photo": 0.7}
# MB of map layers a process works well with: what poollayout.fit asks for before it starts one
MAP_GOOD_MB = {"main": 150, "block": 300, "road": 200, "far": 150, "farbld": 150, "late": 150, "photo": 150}
# MB a job of a held pool may add before the next look at the server's memory (admit_mb)
JOB_MB = {"far tile": 300, "far building": 300}
ADMIT_FRESH_S = 15.0                # s a started job's MB is still set aside: memwatch looks every 5 s

log = logging.getLogger("earthd.memcaps")
role = "main"
_caps = None
_lock = threading.Lock()
_hits, _misses, _sizes = {}, {}, {}


def _overrides(text=None):
    """{cache or "role.cache": bytes} of BNGE_MEM_CAP_MB."""
    out = {}
    for part in (os.environ.get("BNGE_MEM_CAP_MB", "") if text is None else text).split(","):
        name, _, v = part.partition("=")
        name = name.strip()
        r, dot, c = name.rpartition(".")
        try:
            if c in CACHES and (not dot or r in WORK_MB) and float(v) > 0:
                out[name] = int(float(v) * 2 ** 20)
        except ValueError:
            pass                    # (malformed: ignored, the cache's own bound stays)
    return out


def _by_hand(r, hand):
    """{cache: bytes} set by hand for a process of kind r (hand: _overrides())."""
    out = {c: hand[c] for c in CACHES if c in hand}
    out.update({c: hand[f"{r}.{c}"] for c in CACHES if f"{r}.{c}" in hand})
    return out


def _procs(layout):
    return {r: int(n) for r, n in layout.items() if n and int(n) > 0 and r in WORK_MB}


def need_mb(limit_mb, layout, headroom=HEADROOM):
    """The MB {role: processes} needs to work well: headroom (a part of the limit), working memory, the small caches and
    MAP_GOOD_MB. Pure."""
    return headroom * limit_mb + sum(n * (WORK_MB[r] + sum(SMALL_MB[r].values()) + MAP_GOOD_MB[r])
                                     for r, n in _procs(layout).items())


def _fill(room, rows):
    """rows [(processes, span, weight)] -> [MB of each], room MB shared by weight x span, none over its span."""
    got, left = [0.0] * len(rows), max(0.0, room)
    while left > 0.5:
        open_ = [i for i, (_n, span, _w) in enumerate(rows) if got[i] < span - 0.5]
        weight = sum(rows[i][0] * rows[i][1] * rows[i][2] for i in open_)
        if not weight:
            break
        t, spent = left / weight, 0.0
        for i in open_:
            n, span, w = rows[i]
            add = min(span - got[i], t * span * w)
            got[i] += add
            spent += n * add
        left -= spent
    return got


def plan(limit_mb, layout, hand=None):
    """{role: {cache: bytes}} for a limit in MB and {role: processes}, and the MB they add up to with everything else
    the processes hold: over limit_mb when the floors do not fit (too many processes for the limit). The small caches
    get SMALL_MB, the map layers what is left up to MAP_WANT_MB, the small ones the rest of it. hand
    (_overrides()): caps set by hand, taken off first. Pure."""
    procs = _procs(layout)
    held = {r: {c: b / 2 ** 20 for c, b in _by_hand(r, hand or {}).items()} for r in procs}
    mb = {r: {"mapdata": float(MAP_FLOOR_MB[r]), **SMALL_MB[r], **held[r]} for r in procs}
    base = HEADROOM * limit_mb + sum(WORK_MB[r] * n for r, n in procs.items())

    def left():
        return limit_mb - base - sum(n * sum(mb[r].values()) for r, n in procs.items())
    maps = [r for r in procs if "mapdata" not in held[r]]
    for r, more in zip(maps, _fill(left(), [(procs[r], MAP_WANT_MB - MAP_FLOOR_MB[r], MAP_VALUE[r]) for r in maps])):
        mb[r]["mapdata"] += more
    small = [(r, c) for r in procs for c, v in SMALL_MB[r].items()
             if v and c not in held[r] and SMALL_WANT_MB[c] > v]
    for (r, c), more in zip(small, _fill(left(), [(procs[r], SMALL_WANT_MB[c] - mb[r][c], 1.0) for r, c in small])):
        mb[r][c] += more
    out = {r: {c: int(mb[r][c] * 2 ** 20) for c in CACHES} for r in procs}
    return out, base + sum(n * sum(out[r].values()) for r, n in procs.items()) / 2 ** 20


def publish(layout, limit_mb):
    """(the server's own process, before a worker starts) The processes this run has; logs the division."""
    if not ON or not limit_mb:
        return
    global _caps
    os.environ[LAYOUT_ENV] = json.dumps(layout, sort_keys=True)
    _caps = None
    got, total = plan(limit_mb, layout, _overrides())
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
            caps = dict(plan(limit, {**layout, role: max(1, layout.get(role, 0))}, _overrides())[0].get(role, {}))
            caps = {c: b for c, b in caps.items() if b}
    caps.update(_by_hand(role, _overrides()))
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
            root = o.base.obj if isinstance(o.base, memoryview) else o.base
            if id(o) in seen or isinstance(root, mmap.mmap):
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
