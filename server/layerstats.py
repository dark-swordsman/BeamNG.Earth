"""Where this process's map layer loads spend their time, by layer (a fork diagnostic, off by default).

BNGE_MAP_STATS=1      count them. One log line per process, its totals since it started: every BNGE_CACHE_LOG_S seconds
                      (memcaps' log thread) and at exit. A process that is killed writes no exit line: its last
                      periodic one stands.

For each layer: loads, how many were repeats (this process had loaded that cell's layer before), restored (the roads
kept on disk, roadlayercache) and failed, the MB they count for in the cache, wall and CPU seconds of the loading
threads, and both by step, the largest first. Then who asked for the layers that were not in memory.

A step's seconds are its own: what a step inside it took is that one's. CPU is the loading thread's alone (Windows
counts it in steps of ~16 ms), so wall without CPU is a wait: a download, the disk, Python's lock, a core.

Steps: fetch (download), read (the cell archive's file), unpack (its decompression and parsing: one native call),
lean (tagcolumn), wait (another thread or process loading the same), mirror (the mapped copy opened), npz (a cell file
read and decompressed), build (made from the sources), load (the rest of getting the arrays); key, r-read, r-unpack,
r-make, restore (a kept roads layer: file, decompression, objects, the rest); osm, local, lanes, sections, smooth,
store, drive (the roads' own steps); buildings; raster; rest.

"roads not kept": how many roads layers were made and not kept on disk (roadlayercache), by reason: split (its lane
sections split out: mapdata.SPLIT_KEPT), no key (a stand-in, nothing to keep it under), stand-in, expires, fault,
rail_tags / lane_tags / osm_tags (that join not whole), neighbour, neighbour tags, or what the file cannot give back.
Those cells are made again at the next load.

No layer is made otherwise for it."""
import atexit
import contextlib
import logging
import os
import sys
import threading
import time

ON = os.environ.get("BNGE_MAP_STATS", "0") == "1"
SEEN_MAX = 65536        # (cell, layer)s remembered to tell a repeat; past it a new one counts as a first load
STEPS_SHOWN, ASKERS_SHOWN = 8, 4

log = logging.getLogger("earthd.layerstats")
_lock = threading.Lock()
_layers = {}            # layer -> [loads, repeats, restored, failed, bytes, wall, cpu, {step: [wall, cpu]}]
_seen = set()
_askers = {}            # (layer, who) -> times
_unkept = {}            # why -> roads layers made and not kept on disk for it
_here = threading.local()
_nothing = contextlib.nullcontext()


class _Load:
    """One layer's load on this thread. t, c: where the step under way began; in_t, in_c: taken by steps inside it."""

    __slots__ = ("cell", "layer", "t0", "c0", "t", "c", "in_t", "in_c", "steps", "restored", "nbytes", "before")

    def __init__(self, cell, layer, before):
        self.cell, self.layer, self.before = cell, layer, before
        self.steps, self.restored, self.nbytes = {}, False, None
        self.in_t = self.in_c = 0.0
        self.t0 = self.t = time.perf_counter()
        self.c0 = self.c = time.thread_time()

    def _add(self, step, wall, cpu):
        s = self.steps.get(step)
        if s is None:
            self.steps[step] = [wall, cpu]
        else:
            s[0] += wall
            s[1] += cpu

    def mark(self, step):
        """The time since the last mark was step's (without the spans inside it)."""
        t, c = time.perf_counter(), time.thread_time()
        self._add(step, t - self.t - self.in_t, c - self.c - self.in_c)
        self.t, self.c, self.in_t, self.in_c = t, c, 0.0, 0.0


class _Span:
    __slots__ = ("load", "step", "t", "c", "in_t", "in_c")

    def __init__(self, load, step):
        self.load, self.step = load, step

    def __enter__(self):
        r = self.load
        self.in_t, self.in_c, r.in_t, r.in_c = r.in_t, r.in_c, 0.0, 0.0     # (the outer step's, put back at the end)
        self.t, self.c = time.perf_counter(), time.thread_time()

    def __exit__(self, *_exc):
        r = self.load
        wall, cpu = time.perf_counter() - self.t, time.thread_time() - self.c
        r._add(self.step, wall - r.in_t, cpu - r.in_c)
        r.in_t, r.in_c = self.in_t + wall, self.in_c + cpu


def begin(cell, layer):
    """The _Load of a layer this thread starts loading, or None (off). end() it."""
    if not ON:
        return None
    r = _here.load = _Load(str(cell), str(layer), getattr(_here, "load", None))
    return r


def span(step):
    """with span(step): this block's time is step's, in the load under way on this thread (none: nothing)."""
    r = getattr(_here, "load", None) if ON else None
    return _nothing if r is None else _Span(r, step)


def end(r):
    """r's load is over; one whose nbytes was never set failed."""
    if r is None:
        return
    r.mark("rest")
    _here.load = r.before
    k = (r.cell, r.layer)
    with _lock:
        a = _layers.setdefault(r.layer, [0, 0, 0, 0, 0, 0.0, 0.0, {}])
        a[0] += 1
        a[1] += k in _seen
        a[2] += r.restored
        a[3] += r.nbytes is None
        a[4] += r.nbytes or 0
        a[5] += r.t - r.t0
        a[6] += r.c - r.c0
        for step, (wall, cpu) in r.steps.items():
            s = a[7].setdefault(step, [0.0, 0.0])
            s[0] += wall
            s[1] += cpu
        if r.nbytes is not None and len(_seen) < SEEN_MAX:
            _seen.add(k)


_THROUGH = ("mapdata", "mapcells", "runtimeprofiler", "thread", "threading", "layerstats", "revisit")     # (passed on the way to the asker)
_NAMES = ("<lambda>", "infra_fn", "water_fn", "land_fn", "bld_fn", "cell_fn", "one")


@contextlib.contextmanager
def _named(who):
    before, _here.who = getattr(_here, "who", None), who
    try:
        yield
    finally:
        _here.who = before


def asking(who):
    """with asking(who): the layers this thread asks for are asked by who (caller() of the thread it works for)."""
    return _nothing if who is None else _named(who)


def caller(skip=("gradesep.run", "gradesep._neighbours", "roads._near_layers")):
    """Who runs now (module.function), the neighbour loader's own functions passed over."""
    return _asker(sys._getframe(1), skip)


def asked(layer):
    """A layer not in memory asked for: by whom, from the stack (module.function; only here, at a miss)."""
    if not ON:
        return
    who = getattr(_here, "who", None) or _asker(sys._getframe(1))
    with _lock:
        _askers[layer, who] = _askers.get((layer, who), 0) + 1


def _asker(f, skip=()):
    who = "?"
    while f is not None:
        mod = os.path.splitext(os.path.basename(f.f_code.co_filename))[0]
        if mod not in _THROUGH and f"{mod}.{f.f_code.co_name}" not in skip:
            who = f"{mod}.{f.f_code.co_name}"
            if f.f_code.co_name not in _NAMES:
                break
        f = f.f_back
    return who


def unkept(why):
    """A roads layer made and not kept on disk (roadlayercache), and why: made again at its next load."""
    if ON:
        with _lock:
            _unkept[why] = _unkept.get(why, 0) + 1


def line():
    """The totals so far as one log line, or None: nothing loaded."""
    with _lock:
        layers = {n: (*a[:7], {s: tuple(v) for s, v in a[7].items()}) for n, a in _layers.items()}
        askers = dict(_askers)
        why = sorted(_unkept.items(), key=lambda x: (-x[1], x[0]))
    if not layers:
        return None
    import memcaps
    out = []
    for n, (loads, repeats, restored, failed, size, wall, cpu, steps) in sorted(layers.items(), key=lambda x: (-x[1][5], x[0])):
        top = sorted(steps.items(), key=lambda x: (-x[1][0], x[0]))[:STEPS_SHOWN]
        who = sorted(((w, c) for (ly, w), c in askers.items() if ly == n), key=lambda x: (-x[1], x[0]))[:ASKERS_SHOWN]
        out.append(f"{n} {loads} loads {repeats} repeats {restored} restored {failed} failed {size / 1e6:.0f} MB "
                   f"{wall:.2f}/{cpu:.2f} s (" + ", ".join(f"{s} {w:.2f}/{c:.2f}" for s, (w, c) in top) + ")"
                   + (" asked by " + ", ".join(f"{w} {c}" for w, c in who) if who else ""))
    if why:
        out.append("roads not kept: " + ", ".join(f"{w} {c}" for w, c in why[:STEPS_SHOWN]))
    return f"map layers: {memcaps.role} pid {os.getpid()}, wall/cpu: " + "; ".join(out)


def write():
    """The line in the log (memcaps' log thread; exit)."""
    try:
        text = line() if ON else None
        if text:
            log.info("%s", text)
    except Exception as e:      # (a diagnostic: never its process's failure)
        log.debug("map layers: %s: %s", type(e).__name__, e)


def _forget():
    """(a forked child: its own counts, and no lock another thread held)"""
    global _lock
    _lock = threading.Lock()
    _layers.clear()
    _askers.clear()
    _unkept.clear()
    _seen.clear()


if ON:
    atexit.register(write)
    if hasattr(os, "register_at_fork"):
        os.register_at_fork(after_in_child=_forget)
