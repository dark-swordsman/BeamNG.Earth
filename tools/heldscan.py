"""What a server process still holds, by owner: every map layer's columns and remembered tables (feats.__dict__ keys), then
every module global. Each object is counted once, for the first owner that reaches it (layer tables before globals).
Called in the process itself (tools/jobbench.py run --held FILE)."""
import gc
import json
import os
import sys
import types
import weakref


def _walk(root, seen, stops):
    """(bytes in arrays / bytes buffers, bytes in other Python objects, count of those) newly reached from root."""
    import numpy as np
    arr = obj = n = 0
    todo = [root]
    while todo:
        o = todo.pop()
        if id(o) in seen or isinstance(o, stops):
            continue
        seen.add(id(o))
        if isinstance(o, np.ndarray):
            if o.base is None:
                arr += o.nbytes
            elif isinstance(o.base, (np.ndarray, bytes, bytearray, memoryview)):
                todo.append(o.base)
            elif type(o.base).__name__ == "PySliceContainer":       # (a vector of Rust's, handed over)
                if id(o.base) not in seen:
                    seen.add(id(o.base))
                    arr += o.nbytes
            else:
                todo.append(o.base)                                 # (a mapped file: its pages not counted)
            if o.dtype.hasobject:
                todo.extend(o.ravel().tolist())
            continue
        if isinstance(o, memoryview):
            todo.append(o.obj)
            continue
        size = sys.getsizeof(o)
        if isinstance(o, (bytes, bytearray)):
            arr += size
        else:
            obj += size
            n += 1
        if not isinstance(o, (str, bytes, bytearray, int, float)):
            todo.extend(gc.get_referents(o))
    return arr, obj, n


def _smaps():
    """{kind of mapping: kB resident} of this process (Linux)."""
    out, kind = {}, ""
    try:
        with open("/proc/self/smaps") as f:
            for l in f:
                w = l.split()
                if "-" in w[0] and not w[0].endswith(":"):
                    kind = w[5] if len(w) > 5 else "anonymous mappings"
                    if kind.startswith("/"):
                        kind = "file " + kind.rsplit("/", 1)[-1] if ".so" in kind else "file (data)"
                elif w[0] in ("Private_Dirty:", "Private_Clean:", "Shared_Clean:", "Shared_Dirty:"):
                    out[kind] = out.get(kind, 0) + int(w[1])
    except OSError:
        pass
    return out


def scan(path):
    if os.environ.get("HELD_EXTRA"):
        exec(compile(open(os.environ["HELD_EXTRA"]).read(), "extra", "exec"), {})
        return
    import mapgeom
    gc.collect()
    # (what is resident beside it: before and after the freed memory is handed back, and by kind of mapping)
    import ctypes
    if os.environ.get("MALLOC_CONF", "").startswith("prof:true"):     # (LD_PRELOAD=libjemalloc: who allocated what is held)
        name = ctypes.c_char_p((path + ".heap").encode())
        print("jemalloc dump:", ctypes.CDLL(None).mallctl(b"prof.dump", None, None, ctypes.byref(name), ctypes.sizeof(name)))
        return
    before = _smaps()
    libc = ctypes.CDLL(None)
    if hasattr(libc, "mallinfo2"):
        class Info(ctypes.Structure):
            _fields_ = [(k, ctypes.c_size_t) for k in ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks",
                                                       "uordblks", "fordblks", "keepcost")]
        libc.mallinfo2.restype = Info
        i = libc.mallinfo2()
        print(f"malloc MB: in use {i.uordblks >> 20}, free inside {i.fordblks >> 20}, own mappings {i.hblkhd >> 20}")
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        pass
    print("MB resident by mapping, now / after malloc_trim:")
    after = _smaps()
    for k in sorted(before, key=lambda k: -before[k]):
        if before[k] > 3000:
            print(f"{k:60s} {before[k] / 1024:8.0f} {after.get(k, 0) / 1024:8.0f}")
    sys._debugmallocstats()
    stops = (type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType, types.FrameType,
             types.CodeType, weakref.ref, mapgeom.Features)
    layers = [o for o in gc.get_objects() if isinstance(o, mapgeom.Features)]
    seen, by = {id(layers)}, {}
    seen.update(id(f.__dict__) for f in layers)
    base = {k for f in layers for k in f.__dict__ if not k.startswith("_")}
    for want in (True, False):          # (the columns first: a table that only points at them is not charged)
        for f in layers:
            for k, v in list(f.__dict__.items()):
                if (k in base) == want and k in ("attrs", "rules"):         # (by column)
                    for name, c in v.items():
                        for part, x in ((name, c),) if k == "attrs" else ((f"{name}.{n}", y) for n, y in vars(c).items()):
                            got = by.setdefault(f"{f.layer} {k} {part} {getattr(x, 'dtype', type(x).__name__)}"[:60].rstrip("0123456789"),
                                                [0, 0, 0, 0])
                            for i, y in enumerate(_walk(x, seen, stops)):
                                got[i] += y
                            got[3] += 1
                elif (k in base) == want:
                    got = by.setdefault("layer " + k, [0, 0, 0, 0])
                    for i, x in enumerate(_walk(v, seen, stops)):
                        got[i] += x
                    got[3] += 1
    stops_own = ()
    for name, m in sorted(sys.modules.items()):
        if getattr(m, "__file__", None) and "/server/" in m.__file__:
            todo = list(vars(m).items())
            if name == "blockworker" and "_s" in vars(m):       # (the worker's own state: by its fields)
                todo = [(f"_s.{k}", v) for k, v in vars(m._s).items()] + todo
                import grading
                pls = [p for p in gc.get_objects() if type(p).__name__ in ("_Planner", "PlanStore", "Grader")]
                mds = [p for p in gc.get_objects() if type(p).__name__ in ("MapData", "Reader")]
                for x in [getattr(m._s, "sea", None), *pls, *mds]:
                    todo = [(f"{type(x).__name__}.{k}", v) for k, v in getattr(x, "__dict__", {}).items()] + todo
            for k, v in todo:
                got = _walk(v, seen, stops) if not isinstance(v, stops_own) else (0, 0, 0)
                if got[0] + got[1] > 50000:
                    one = by.setdefault(f"{name}.{k}", [0, 0, 0, 0])
                    for i, y in enumerate((*got, 1)):
                        one[i] += y
    rows = sorted(([k, *v] for k, v in by.items()), key=lambda r: -(r[1] + r[2]))
    with open(path, "w") as f:
        json.dump({"layers": len(layers), "rows": rows}, f)
    print(f"{'owner':44s} {'arrays MB':>9s} {'objects MB':>10s} {'objects':>9s} {'layers':>6s}")
    for k, a, o, n, c in rows[:110]:
        print(f"{k:44s} {a / 1e6:9.1f} {o / 1e6:10.1f} {n:9d} {c:6d}")
    print(f"total {sum(r[1] for r in rows) / 1e6:.0f} MB arrays, {sum(r[2] for r in rows) / 1e6:.0f} MB objects")
