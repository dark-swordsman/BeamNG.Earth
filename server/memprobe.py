"""Debug (fork): what a server process's memory is made of. BNGE_MEMPROBE=<absolute dir> turns it on (Linux only);
unset (the default) ON is False and every hook is one test of it.

Each process appends JSON lines to <dir>/<pid>.jsonl:
  stage   (worker) memory at a point of its start: "spawned" (blockworker imported, before init), "ready" (after it)
  job     (worker) one job: fn, t0, t1 (unix s), the resident memory before, its high water mark and after it, after the
          memory ceiling's shed; peakAt: the stack at the highest sample (every POLL_S), one line a frame
  deep    a snapshot, when <dir>/ask holds a new number: the process forks and the CHILD, a frozen copy, is inspected,
          so every process is seen at the same moment and the server goes on. See _deep.
Attribution only: the copy costs memory (pages written while it lives) and CPU. tools/memprobe_report.py reads it.
"""
import collections
import ctypes
import gc
import json
import os
import re
import sys
import threading
import time

DIR = os.environ.get("BNGE_MEMPROBE", "")
ON = bool(DIR) and os.path.isabs(DIR) and sys.platform.startswith("linux")
# BNGE_MEMPROBE_LIGHT=1: no job records and no snapshots, only the "stats" answer when asked (ask: "stats..."), for timing runs
LIGHT = ON and os.environ.get("BNGE_MEMPROBE_LIGHT", "") == "1"
POLL_S = 1.0 if LIGHT else 0.05
DEEP_AT_ONCE = 3            # copies inspected at the same time (a lock file each), the others wait as they are
HASH_MIN = 64 * 1024        # arrays from this size are named by their content (the same data in several processes)
_name = "main"
_started = False
_job = None                 # [max resident MB, stack] of the running job
_page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


def _write(rec):
    rec["pid"], rec["pool"], rec["t"] = os.getpid() if "pid" not in rec else rec["pid"], _name, time.time()
    fd = os.open(os.path.join(DIR, f"{rec['pid']}.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(rec) + "\n").encode())
    finally:
        os.close(fd)


def _status():
    out = {}
    with open("/proc/self/status") as f:
        for line in f:
            k, _, v = line.partition(":")
            if k in ("VmRSS", "VmHWM", "RssAnon", "RssFile", "RssShmem", "VmSwap"):
                out[k] = round(int(v.split()[0]) / 1024, 1)
    return out


def _rss():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * _page / 2 ** 20


def _stack(frame, n=14):
    out = []
    while frame is not None and len(out) < n:
        c = frame.f_code
        out.append(f"{os.path.basename(c.co_filename)}:{frame.f_lineno} {c.co_name}")
        frame = frame.f_back
    return out


def _poll():
    seen = _asked()
    n = 0
    while True:
        time.sleep(POLL_S)
        try:
            j = _job
            if j is not None:
                mb = _rss()
                if mb > j[0] + 16:
                    j[0], j[1] = mb, _stack(sys._current_frames().get(j[2]))      # (no name kept on the frame)
            n += 1
            if LIGHT or n % 10 == 0:
                a = _asked()
                if a != seen:
                    seen = a
                    if a.startswith("stats"):
                        _stats(a)
                    elif LIGHT:
                        pass
                    elif ":" not in a or a.split(":")[0] == _name:    # ("main:90": that pool's processes alone)
                        _deep(a.replace(":", "-").replace(" ", ""))
        except Exception as e:
            _write({"ev": "error", "e": f"{type(e).__name__}: {e}"})


def _asked():
    try:
        with open(os.path.join(DIR, "ask")) as f:
            return f.read().strip()
    except OSError:
        return ""


_roots = None


def start(name, roots=None):
    """This process is probed from here on (once). roots: () -> [(name, object)] looked at first (the Server's)."""
    global _name, _started, _roots
    if not ON or _started:
        return
    _name, _started, _roots = name, True, roots
    threading.Thread(target=_poll, daemon=True, name="memprobe").start()


def stage(name, what):
    global _name
    if ON and not LIGHT:
        _name = name
        _write({"ev": "stage", "what": what, **_status()})


def job(call, fn, args, kwargs):
    """call(fn, args, kwargs) (pools._call) with its memory recorded."""
    global _job
    if LIGHT:
        return call(fn, args, kwargs)
    try:
        with open("/proc/self/clear_refs", "w") as f:
            f.write("5")                        # (VmHWM back to the resident size)
    except OSError:
        pass
    before, t0 = _status(), time.time()
    _job = j = [before["VmRSS"], [], threading.get_ident()]
    try:
        return call(fn, args, kwargs)
    finally:
        _job = None
        s = _status()
        _write({"ev": "job", "fn": getattr(fn, "__name__", str(fn)), "t0": t0, "t1": time.time(),
                "before": before["VmRSS"], "hwm": s["VmHWM"], "after": s["VmRSS"], "swap": s["VmSwap"],
                "seen": round(j[0], 1), "peakAt": j[1]})


# --- the snapshot -----------------------------------------------------------------------------------------------------

def _maps():
    """{class: {rss, pss, anon, swap, huge ... MB}} from smaps, and the anonymous readable areas [(lo, hi)]."""
    by, areas, cur = {}, [], None
    keys = {"Rss": "rss", "Pss": "pss", "Private_Clean": "pc", "Private_Dirty": "pd", "Anonymous": "anon",
            "AnonHugePages": "huge", "Swap": "swap", "Size": "size"}
    with open("/proc/self/smaps") as f:
        for line in f:
            head = line.split(None, 5)
            if "-" in head[0] and not head[0].endswith(":"):
                lo, hi = (int(x, 16) for x in head[0].split("-"))
                path = head[5].strip() if len(head) > 5 else ""
                if path.startswith("/") and not path.startswith(("/dev/shm", "/dev/zero")):
                    b = os.path.basename(path)
                    cls = "file:" + (b if ".so" in b or "python" in b else "data " + os.path.basename(
                        os.path.dirname(path)))
                else:
                    cls = path or "anon (no name)"
                    cls = re.sub(r"[0-9]+", "N", cls)
                    if "r" in head[1] and not cls.startswith(("[v", "/")):
                        areas.append((lo, hi))
                cur = by.setdefault(cls, collections.Counter())
                cur["n"] += 1
                continue
            k = keys.get(line.split(":", 1)[0])
            if k:
                cur[k] += int(line.split()[1])
    return {c: {k: (v if k == "n" else round(v / 1024, 2)) for k, v in m.items()} for c, m in by.items()
            if m["rss"] + m["swap"] >= 512}, areas


class _MI2(ctypes.Structure):
    _fields_ = [(n, ctypes.c_size_t) for n in ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks",
                                               "uordblks", "fordblks", "keepcost")]


def _malloc():
    libc = ctypes.CDLL("libc.so.6")
    libc.mallinfo2.restype = _MI2
    m = libc.mallinfo2()
    mb = 2 ** 20
    return {"in_use": round(m.uordblks / mb, 1), "mmapped": round(m.hblkhd / mb, 1), "free": round(m.fordblks / mb, 1),
            "arenas": round(m.arena / mb, 1)}


def _pymalloc():
    """pymalloc's own numbers (objects of up to 512 bytes): MB of arenas, in live blocks, in free pools and blocks."""
    libc = ctypes.CDLL("libc.so.6")
    buf, size = ctypes.c_char_p(), ctypes.c_size_t()
    libc.open_memstream.restype = ctypes.c_void_p
    libc.fclose.argtypes = (ctypes.c_void_p,)
    fp = libc.open_memstream(ctypes.byref(buf), ctypes.byref(size))
    fnc = ctypes.pythonapi._PyObject_DebugMallocStats
    fnc.argtypes, fnc.restype = (ctypes.c_void_p,), ctypes.c_int
    fnc(fp)
    libc.fclose(fp)
    out = {}
    for line in buf.value.decode("ascii", "replace").splitlines():
        if "=" not in line:
            continue
        k, _, v = line.rpartition("=")
        v = v.strip().replace(",", "")
        k = k.strip()
        if v.isdigit():
            for want, name in (("arenas *", "arenas"), ("bytes in allocated blocks", "live"),
                               ("bytes in available blocks", "free_blocks"), ("unused pools", "free_pools"),
                               ("bytes lost", "lost")):
                if want in k:
                    out[name] = max(out.get(name, 0), round(int(v) / 2 ** 20, 1))
    return out


def _pages(areas, path):
    """8 byte hashes of every anonymous page in RAM or swap (the same page in several processes: the report). Returns
    (pages, zero pages)."""
    import hashlib
    zero = hashlib.blake2b(bytes(_page), digest_size=8).digest()
    n = z = 0
    mem = os.open("/proc/self/mem", os.O_RDONLY)
    pm = os.open("/proc/self/pagemap", os.O_RDONLY)
    with open(path, "wb") as out:
        for lo, hi in areas:
            for a in range(lo, hi, 2 ** 21):
                b = min(hi, a + 2 ** 21)
                try:
                    ent = memoryview(os.pread(pm, (b - a) // _page * 8, a // _page * 8)).cast("Q")
                    if not any(e >> 62 for e in ent):
                        continue
                    data = memoryview(os.pread(mem, b - a, a))
                except OSError:
                    continue
                got = []
                for i, e in enumerate(ent):
                    if e >> 62:
                        h = hashlib.blake2b(data[i * _page:(i + 1) * _page], digest_size=8).digest()
                        n += 1
                        if h == zero:
                            z += 1
                        else:
                            got.append(h)
                out.write(b"".join(got))
    os.close(mem)
    os.close(pm)
    return n, z


def _walk(roots, big, stops, cells):
    """[{root, arrays, bytes, objects (MB), n, types}] of what is reachable from each (name, object) of roots, each
    object counted for the first root that reaches it; the last root is every object left. big: {digest: [MB, root,
    shape]} of the arrays from HASH_MIN, by content. stops: ids of objects another root owns: not walked into from
    elsewhere. A root may be (name, object, cell): the same names are summed, cells gets {cell: MB}."""
    import hashlib
    import mmap
    import numpy as np
    seen, buffers, out = set(), set(), []
    keep = []                       # (what the walk makes stays alive: no id is used again)
    skip_types = (type(sys), type)
    getref, sizeof = gc.get_referents, sys.getsizeof

    def named(root, o, data, nb):
        if nb >= HASH_MIN:
            try:
                h = hashlib.blake2b(data, digest_size=8).hexdigest()
            except Exception:
                return
            e = big.setdefault(h, [0.0, root, str(getattr(o, "dtype", "bytes")), str(getattr(o, "shape", ""))])
            e[0] += nb / 2 ** 20

    def run(name, start, modules_too=False):
        arr = byt = obj = n = 0
        types, stack = collections.Counter(), list(start)
        top = {id(o) for o in start}
        while stack:
            nxt, more = [], []      # (looked at: what they refer to comes next; not looked at yet)
            for o in stack:
                i = id(o)
                if i in seen or (i in stops and i not in top and not modules_too):
                    continue
                seen.add(i)
                t = type(o)
                if not modules_too and t in skip_types:
                    seen.discard(i)
                    continue
                n += 1
                if isinstance(o, np.ndarray):
                    b = o.base
                    while isinstance(b, np.ndarray):
                        if id(b) not in seen:
                            seen.add(id(b))
                        o, b = b, b.base
                    if b is not None and not isinstance(b, (bytes, bytearray, memoryview, mmap.mmap)):
                        pass                    # (a native buffer: the data counted here)
                    elif b is not None:         # (a view of a buffer: the buffer is counted, its use noted by type)
                        views["view " + re.sub("[0-9]+", "", o.dtype.str if o.dtype.names is None else "struct")
                              if o.dtype.kind in "US" else "view " + str(o.dtype)[:12]] += o.nbytes
                        more.append(b)
                        continue
                    p = o.__array_interface__["data"][0]
                    if o.nbytes and p not in buffers:
                        buffers.add(p)
                        arr += o.nbytes
                        types["ndarray " + str(o.dtype) if o.dtype.names is None else "ndarray struct"] += o.nbytes
                        named(name, o, np.ascontiguousarray(o).view(np.uint8).reshape(-1).data
                              if o.dtype != object else b"", o.nbytes)
                    if o.dtype == object:
                        keep.append(o.tolist())
                        more.append(keep[-1])
                    continue
                if t is bytes or t is bytearray:
                    byt += sizeof(o)
                    types[t.__name__] += sizeof(o)
                    named(name, o, o, len(o))
                    continue
                if t is memoryview:
                    try:
                        more.append(o.obj)
                    except ValueError:          # (released)
                        pass
                    continue
                if t is mmap.mmap:
                    types["mmap (file)"] += len(o)
                    continue
                try:
                    s = sizeof(o)
                except Exception:
                    s = 0
                obj += s
                types[t.__name__] += s
                nxt.append(o)
            nxt = [o for o in nxt if type(o) not in (str, int, float)]
            stack = (getref(*nxt) if nxt else []) + more
        mb = 2 ** 20
        e = sums.setdefault(name, [0.0, 0.0, 0.0, 0, collections.Counter(), 0, collections.Counter()])
        for k, v in enumerate((arr / mb, byt / mb, obj / mb, n)):
            e[k] += v
        e[4].update(types)
        e[5] += len(start[0]) if len(start) == 1 and hasattr(type(start[0]), "__len__") else 1
        e[6].update(views)
        views.clear()
        return (arr + byt + obj) / mb

    sums, views = {}, collections.Counter()
    for r in roots:
        got = run(r[0], [r[1]])
        if len(r) > 2:
            cells[r[2]] = round(cells.get(r[2], 0.0) + got, 2)
    seen.update(map(id, (seen, buffers, keep, big, out, roots, sums, cells, stops)))      # (this walk's own)
    run("(everything else)", gc.get_objects(), modules_too=True)
    return [{"root": k, "arrays": round(e[0], 1), "bytes": round(e[1], 1), "objects": round(e[2], 1), "n": e[3],
             "len": e[5], "types": {t: round(v / 2 ** 20, 1) for t, v in e[4].most_common(12) if v > 2 ** 18},
             "views": {t: round(v / 2 ** 20, 1) for t, v in e[6].most_common(12) if v > 2 ** 18}}
            for k, e in sums.items() if e[0] + e[1] + e[2] > 0.5]


BASE = ("layer", "ids", "kind", "lonlat", "en", "own", "clipped", "ring", "part", "attrs")


def _split_roots(facts):
    """(roots, stops): the map data's decoded layers by layer and attribute (its columns; each memo kept on the layer),
    the planners' and the chain stores' attributes. facts gets each cache's own count and estimate."""
    roots, stops, found = [], set(), collections.defaultdict(list)
    for o in gc.get_objects():
        t = type(o).__name__
        if t in ("MapData", "PlanStore", "_Planner", "BridgeProfiles", "TunnelProfiles", "Dem", "SeaCarver", "Imagery",
                 "Grader", "Features", "Server") or (t == "_State" and type(o).__module__ == "blockworker"):
            found[t].append(o)
    for t, objs in found.items():
        stops.update(map(id, objs))
    for md in found["MapData"]:
        mem = md.__dict__.get("_mem") or {}
        est = collections.Counter()
        for (cell, layer), e in list(mem.items()):
            est[layer] += e[2] / 2 ** 20
            stops.add(id(e[0]))
            d = getattr(e[0], "__dict__", None)
            if d is None:
                roots.append((f"map.{layer} raster", e[0], f"{cell} {layer}"))
                continue
            for k, v in list(d.items()):
                part = "columns" if not k.startswith("_") else k
                roots.append((f"map.{layer} {part}", v, f"{cell} {layer}" + ("" if part == "columns" else " memos")))
        facts.append({"cache": "map layers", "n": len(mem), "cells": len({c for c, _l in mem}),
                      "est": round(md.__dict__.get("_mem_bytes", 0) / 2 ** 20, 1),
                      "slim_est": round(md.__dict__.get("_slim_bytes", 0) / 2 ** 20, 1),
                      "by_layer": {k: round(v, 1) for k, v in est.most_common(12)}})
        # (the map data's other parts, one level into its objects: cip._arch, osm_shards._mem ...)
        for k, v in list(vars(md).items()):
            d = getattr(v, "__dict__", None)
            if k == "_mem" or id(v) in stops:
                continue
            if isinstance(d, dict) and not callable(v):
                stops.add(id(v))
                roots += [(f"mapdata.{k}.{k2}", v2) for k2, v2 in list(d.items())]
            else:
                roots.append((f"mapdata.{k}", v))
    for t in ("_Planner", "BridgeProfiles", "TunnelProfiles"):
        facts.append({"cache": t, "n": len(found[t])})
        for o in found[t]:
            roots += [(f"{t}.{k}", v) for k, v in list(getattr(o, "__dict__", {}).items()) if id(v) not in stops]
    for t in ("Dem", "SeaCarver", "Imagery"):
        for o in found[t]:
            facts.append({"cache": t, **{k: len(v) for k, v in list(vars(o).items())
                                         if isinstance(v, (dict, list, set)) and len(v)}})
    rest = [f for f in found["Features"] if not any(f is e[0] for md in found["MapData"]
                                                    for e in (md.__dict__.get("_mem") or {}).values())]
    facts.append({"cache": "Features outside the map cache", "n": len(rest)})
    _split_roots.rest = [f for f in rest if hasattr(f, "__dict__")]
    late = [(f"layers not in the map cache: {getattr(f, 'layer', '?')}", list(vars(f).values()) if hasattr(
        f, "__dict__") else f) for f in rest]
    return roots, late, stops


def _stats(ask):
    """The map data's own counters (loads, decode_s ...), the layers it keeps, and the ones alive outside it."""
    feats, md = [], []
    for o in gc.get_objects():
        n = type(o).__name__
        if n == "Features" and hasattr(o, "__dict__"):
            feats.append(o)
        elif n == "MapData":
            md.append(o)
    kept = {id(e[0]) for m in md for e in list(m.__dict__.get("_mem", {}).values())}
    out = [f for f in feats if id(f) not in kept]
    rel, mdm = sys.modules.get("maprelease"), sys.modules.get("mapdata")
    _write({"ev": "stats", "ask": ask, **_status(), "kept": len(kept), "outside": len(out),
            "outsideMB": round(sum(map(_own_mb, out)), 1), "est": round(sum(m.__dict__.get("_mem_bytes", 0) for m in md) / 1e6, 1),
            "cell": [dict(m.__dict__.get("_cell_stats", {})) for m in md],
            "decodes": dict(getattr(mdm, "_DECODES", {})), "release": dict(getattr(rel, "stats", {}))})


def _holders(objs, sizes, depth=9):
    """Who keeps objs alive: [{path, mb, n, ends}] by the shortest chains of references from each up to something with a
    name (a module's global, a class, one of the server's own objects, a running frame). One pass over every object a
    level, whatever the number of objs."""
    named = ("MapData", "_Planner", "PlanStore", "_State", "Server", "Grader", "BridgeProfiles", "TunnelProfiles",
             "SeaCarver", "Surface", "Vegetation", "RoadWidths", "Conn")
    skip = {id(objs), id(sizes)}
    mods = {id(vars(m)): n for n, m in list(sys.modules.items()) if hasattr(m, "__dict__")}
    allo = gc.get_objects()
    skip.add(id(allo))

    def label(o, child):
        t = type(o)
        if isinstance(o, dict):
            k = next((k for k, v in o.items() if v is child), None)
            return "{" + (k[:40] if isinstance(k, str) and not k[:1].isdigit() else type(k).__name__) + "}"
        if t in (tuple, list, set, frozenset):
            return t.__name__
        if t.__name__ in ("function", "method", "builtin_function_or_method"):
            return f"{t.__name__} {getattr(o, '__qualname__', '')}"
        if t.__name__ == "frame":
            return f"frame {o.f_code.co_name}"
        d = getattr(o, "__dict__", None)
        k = next((k for k, v in d.items() if v is child), None) if isinstance(d, dict) else None
        return t.__name__ + (f".{k}" if k else "")

    seen = {id(o): None for o in objs}
    chain = {id(o): (o, "") for o in objs}      # id -> (object, the path from it down to the layer)
    origin = {id(o): {id(o)} for o in objs}     # id -> the objs below it
    ends = collections.defaultdict(set)
    front = set(chain)
    for _ in range(depth):
        nxt = {}
        for o in allo:
            i = id(o)
            if i in skip or i in seen:
                continue
            for r in gc.get_referents(o):
                if id(r) in front:
                    child, path = chain[id(r)]
                    n = label(o, r) + (" > " + path if path else "")
                    e = nxt.setdefault(i, (o, n, set()))
                    e[2].update(origin[id(r)])
        front = set()
        for i, (o, path, src) in nxt.items():
            if i in mods or isinstance(o, type) or type(o).__name__ in named or type(o).__name__ == "frame":
                ends[(mods.get(i, "") + " " + path).strip()].update(src)
                continue
            seen[i] = None          # (a named end is not: other chains end at it too)
            chain[i], origin[i] = (o, path), src
            front.add(i)
        if not front:
            break
    held = set().union(*ends.values()) if ends else set()
    out = [{"path": k, "mb": round(sum(sizes[i] for i in v), 1), "n": len(v),
            "only": round(sum(sizes[i] for i in v if sum(i in w for w in ends.values()) == 1), 1)} for k, v in ends.items()]
    out.append({"path": "(no named holder found)", "mb": round(sum(v for k, v in sizes.items() if k not in held), 1),
                "n": len(sizes) - len(held), "only": 0})
    return sorted(out, key=lambda e: -e["mb"])[:40]


def _own_mb(f):
    vals = [v for k, v in vars(f).items() if not k.startswith("_")]
    vals += [x for v in vals if isinstance(v, dict) for x in v.values()]
    return sum(getattr(v, "nbytes", 0) for v in vals) / 2 ** 20


def _all_roots(frames):
    """The owners, most telling first: the state's attributes one level into each, the server modules' globals and
    their classes' attributes, then the running threads' locals."""
    here = os.path.dirname(os.path.abspath(__file__))
    plain = (str, int, float, bool, type(None), type(sys), type)
    top = list(_roots()) if _roots is not None else []
    bw = sys.modules.get("blockworker")
    if bw is not None and getattr(bw, "_s", None) is not None:
        top += [(f"_s.{k}", v) for k, v in vars(bw._s).items()]
    states, first, mods = [], [], []
    for name, v in top:
        if isinstance(v, plain):
            continue
        d = getattr(v, "__dict__", None)
        if isinstance(d, dict):
            for k, x in d.items():
                d2 = getattr(x, "__dict__", None)
                if isinstance(d2, dict) and not isinstance(x, plain) and not callable(x):
                    first += [(f"{name}.{k}.{k2}", x2) for k2, x2 in d2.items()
                              if isinstance(x2, (dict, list, set, collections.deque))]
                if isinstance(x, (dict, list, set, collections.deque)):
                    first.append((f"{name}.{k}", x))
        elif isinstance(v, (dict, list, set, collections.deque)):
            first.append((name, v))
        else:
            states.append((name, v))
    import functools
    for mname, mod in sorted(sys.modules.items()):
        if not (getattr(mod, "__file__", "") or "").startswith(here):
            continue
        for k, v in list(vars(mod).items()):
            if isinstance(v, type) and getattr(v, "__module__", "") == mname:
                mods += [(f"{mname}.{k}.{k2}", x) for k2, x in list(vars(v).items())
                         if isinstance(x, (dict, list, set, collections.deque, functools._lru_cache_wrapper))]
            elif k.startswith("__") or isinstance(v, plain):
                continue
            elif isinstance(v, functools._lru_cache_wrapper) and v.__module__ == mname:
                mods.append((f"{mname}.{k} (lru)", v))
            elif not callable(v):
                mods.append((f"{mname}.{k}", v))
    return first + mods + [(f"locals {n}", v) for n, v in frames] + states


def _deep(ask):
    """The process forked; the child writes "deep": maps (smaps by class), malloc (glibc's counts), py (pymalloc's), trimmed (MB
    malloc_trim gave back in the copy: freed memory the process still held in RAM), pages (their hashes in
    <pid>.<ask>.pages), owners (_walk) and big (the large arrays by content)."""
    names = {t.ident: t.name for t in threading.enumerate()}
    frames = collections.defaultdict(list)
    for tid, fr in sys._current_frames().items():
        if tid == threading.get_ident():
            continue
        while fr is not None:
            if "/server/" in fr.f_code.co_filename:
                try:
                    frames[f"{os.path.basename(fr.f_code.co_filename)}:{fr.f_code.co_name}"].append(
                        list(fr.f_locals.values()))
                except Exception:
                    pass
            fr = fr.f_back
    stacks = {names.get(tid, str(tid)): _stack(fr, 8) for tid, fr in sys._current_frames().items()}
    ppid, t0 = os.getpid(), time.time()
    pid = os.fork()
    if pid:
        del frames
        threading.Thread(target=os.waitpid, args=(pid, 0), daemon=True).start()
        return
    try:
        gc.disable()
        ctypes.CDLL(None).prctl(15, b"mprobe", 0, 0, 0)
        import fcntl
        rec = {"ev": "deep", "ask": ask, "pid": ppid, "t0": t0, "threads": len(names), "status": _status()}
        rec["stacks"] = stacks
        rec["maps"], areas = _maps()
        rec["malloc"], rec["py"] = _malloc(), _pymalloc()
        k = ppid % DEEP_AT_ONCE
        lock = os.open(os.path.join(DIR, f"lock{k}"), os.O_RDWR | os.O_CREAT)
        fcntl.flock(lock, fcntl.LOCK_EX)
        rec["pages"] = _pages(areas, os.path.join(DIR, f"{ppid}.{ask}.pages"))
        a = _status()
        ctypes.CDLL("libc.so.6").malloc_trim(0)
        b = _status()
        rec["trimmed"] = round(a["RssAnon"] + a["VmSwap"] - b["RssAnon"] - b["VmSwap"], 1)
        _write(dict(rec, ev="deep0"))
        big, facts, cells = {}, [], {}
        first, late, stops = _split_roots(facts)
        rec["owners"] = _walk(first + _all_roots(list(frames.items())) + late, big, stops, cells)
        rec["caches"], rec["cells"] = facts, dict(sorted(cells.items(), key=lambda kv: -kv[1])[:40])
        rec["big"] = big
        rec["owned"] = True
        _write(rec)
        del first, late, frames, big
        rest = _split_roots.rest
        rec = {"ev": "holders", "ask": ask, "pid": ppid, "n": len(rest),
               "holders": _holders(rest, {id(f): _own_mb(f) for f in rest})}
        rec["took"] = round(time.time() - t0, 1)
        _write(rec)
    except BaseException as e:
        try:
            _write({"ev": "error", "pid": ppid, "e": f"deep: {type(e).__name__}: {e}"})
        except BaseException:
            pass
    finally:
        os._exit(0)
