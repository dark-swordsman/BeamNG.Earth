#!/usr/bin/env python3
"""Run recorded worker jobs again, alone, without a server or the game: same output? less CPU?

  1. Record: start the server with BNGE_JOB_CAPTURE=<folder> and drive or replay a route. Keep the run's cache folder.
  2. python tools/jobbench.py list CAPTURE
  3. python tools/jobbench.py run CAPTURE CACHE --out a.json [--kind roads_geo] [--limit 20] [--env K=V ...] [--tree DIR]
  4. python tools/jobbench.py compare a.json b.json
Single functions, from the same jobs:
  5. ... run ... --grab roads:level_ranges --grab grading:Grader.apply --grab-max 200 --grab-dir FIX    (inputs and results saved)
  6. python tools/jobbench.py calls FIX [--func NAME] [--tree DIR] [--env K=V] [--repeat 5]    (run on them again: same? how fast?)

run takes the jobs of one recorded process at a time (the one with the most jobs of --kind; --proc names another), in
their recorded order, in a fresh process with that process's own set-up, offline. It works on a copy of CACHE without
what the server made (DROP), so the jobs build instead of finding their old results; downloads stay. --tree: another
checkout's server code. Each job: CPU seconds, a digest of what it returned and of each file it wrote.
--profile FILE: cProfile of the whole run (pstats).
Order matters: later jobs find what earlier ones left in memory, as in the server. A job that needed another process's
work (a cell planned there) does it itself here, so single times differ from the server's; compare two runs of the bench.
Captures are pickles: open only your own."""
import argparse
import collections
import functools
import glob
import hashlib
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DROP = ("revisit", "blocks", "plans", "paintmaking", "trash", "xproc-servers", "netgate")
SKIP_ENV = ("BNGE_JOBTRACE", "BNGE_JOBTRACE_RUN", "BNGE_MEMPROBE", "BNGE_MEMPROBE_LIGHT", "BNGE_SAMPLE", "BNGE_JOB_CAPTURE")


VOLATILE = ("time", "stages", "started", "finished", "stage_s", "cpu_s", "wall_s", "took_s")        # (timings in a job's answer: never the same twice)


def load(p):
    with open(p, "rb") as f:
        return pickle.load(f)


def kind(fn):
    while isinstance(fn, functools.partial):
        fn = fn.func
    return getattr(fn, "__name__", str(fn))


def job_kind(rec):
    fn, args = rec["fn"], rec["args"]
    k = kind(fn)
    if args and callable(args[0]) and k not in ("late_job",):   # (a wrapper given the job as its first argument)
        return kind(args[0])
    return k


def remap(v, pairs):
    """v with every path under an old folder moved to the new one."""
    if isinstance(v, str):
        for a, b in pairs:
            if v == a or v.startswith(a + os.sep):
                return b + v[len(a):]
        return v
    if isinstance(v, dict):
        return {k: remap(x, pairs) for k, x in v.items()}
    if type(v) in (list, tuple, set):
        return type(v)(remap(x, pairs) for x in v)
    if isinstance(v, tuple) and hasattr(v, "_fields"):
        return type(v)(*(remap(x, pairs) for x in v))
    if isinstance(v, functools.partial):
        return functools.partial(v.func, *remap(v.args, pairs), **remap(v.keywords, pairs))
    return v


def feed(h, v, pairs, seen):
    """v's value into hash h (types, orders, exact floats and array bytes; paths as recorded)."""
    import numpy as np
    if isinstance(v, np.ndarray):
        h.update(f"A{v.dtype.str}{v.shape}".encode())
        if v.dtype == object:
            for x in v.ravel():
                feed(h, x, pairs, seen)
        else:
            h.update(np.ascontiguousarray(v).tobytes())
    elif isinstance(v, np.generic):
        h.update(f"G{v.dtype.str}".encode() + v.tobytes())
    elif isinstance(v, (bytes, bytearray, memoryview)):
        h.update(b"B" + bytes(v))
    elif isinstance(v, str):
        h.update(b"S" + remap(v, pairs).encode())
    elif isinstance(v, float):
        h.update(b"F" + v.hex().encode())
    elif v is None or isinstance(v, (int, bool)):
        h.update(repr(v).encode() + b";")
    elif isinstance(v, dict):
        v = {k: x for k, x in v.items() if k not in VOLATILE}
        h.update(b"D%d" % len(v))
        for k, x in v.items():
            feed(h, k, pairs, seen)
            feed(h, x, pairs, seen)
    elif isinstance(v, (list, tuple)):
        h.update(f"L{type(v).__name__}{len(v)}".encode())
        for x in v:
            feed(h, x, pairs, seen)
        if getattr(v, "__dict__", None):
            feed(h, vars(v), pairs, seen)
    elif isinstance(v, (set, frozenset)):
        h.update(b"T" + ",".join(sorted(map(repr, v))).encode())
    elif id(v) in seen:
        h.update(b"~")
    else:
        seen.add(id(v))
        h.update(f"O{type(v).__name__}".encode())
        if isinstance(v, BaseException):
            h.update(repr(v).encode())
        state = getattr(v, "__dict__", None)
        if state is None:
            state = {k: getattr(v, k, None) for c in type(v).__mro__ for k in getattr(c, "__slots__", ())}
        feed(h, state, pairs, seen)


def digest(v, pairs):
    h = hashlib.sha256()
    feed(h, v, pairs, set())
    return h.hexdigest()[:16]


def parts(v, pairs, deep=3, at=""):
    """{place in v: digest} of a dict / list / tuple deep levels down: where two answers differ."""
    out = {}
    items = v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, (list, tuple)) and len(v) < 40 else None
    if items is None or deep == 0:
        return {at: digest(v, pairs)}
    for k, x in items:
        if k not in VOLATILE:
            out.update(parts(x, pairs, deep - 1, f"{at}/{k}"))
    return out


def grab(specs, folder, most):
    """The functions specs ("module:function" or "module:Class.method") wrapped: the arguments of up to `most` calls
    each, spread out (every 1st, then rarer ones once full), and what each returned. Arguments are written before the
    call (it may change them). Calls through a name imported elsewhere by "from x import f" are caught there too."""
    import importlib
    import threading
    os.makedirs(folder, exist_ok=True)
    busy = threading.local()
    counts = {}
    for spec in specs:
        mod, _, path = spec.partition(":")
        m = importlib.import_module(mod)
        owner, names = m, path.split(".")
        for n in names[:-1]:
            owner = getattr(owner, n)
        raw = owner.__dict__[names[-1]]
        st = isinstance(raw, staticmethod)
        fn = raw.__func__ if st else raw
        c = counts[spec] = {"calls": 0, "kept": 0, "unwritable": 0}

        def wrapped(*a, __fn=fn, __c=c, __spec=spec, **k):
            n = __c["calls"]
            __c["calls"] += 1
            step = 1 + n // max(1, most)            # (rarer as they go on, so late calls are in too)
            if n % step or __c["kept"] >= 3 * most or getattr(busy, "on", False):
                return __fn(*a, **k)
            busy.on = True
            try:
                try:
                    data = pickle.dumps((a, k), protocol=4)
                except Exception:
                    data = None
                    __c["unwritable"] += 1
            finally:
                busy.on = False
            out = __fn(*a, **k)
            if data is not None:
                __c["kept"] += 1
                with open(os.path.join(folder, f"{__spec.replace(':', '-')}-{n:06d}.pkl"), "wb") as f:
                    pickle.dump({"spec": __spec, "args": data, "digest": digest(out, [])}, f, protocol=4)
            return out
        functools.update_wrapper(wrapped, fn)
        setattr(owner, names[-1], staticmethod(wrapped) if st else wrapped)
        if owner is m:
            for other in list(sys.modules.values()):
                if other is not m and getattr(other, "__dict__", {}).get(names[-1]) is fn:
                    setattr(other, names[-1], wrapped)
    return counts


def calls(a):
    """Saved calls run again."""
    import importlib
    for kv in a.env:
        k, _, v = kv.partition("=")
        os.environ[k] = v
    sys.path.insert(0, os.path.join(os.path.abspath(a.tree), "server"))
    by, bad = collections.defaultdict(lambda: [0, 0.0, 0]), 0
    for p in sorted(glob.glob(os.path.join(a.folder, "*.pkl"))):
        rec = load(p)
        if a.func and a.func not in rec["spec"]:
            continue
        mod, _, path = rec["spec"].partition(":")
        fn = functools.reduce(getattr, path.split("."), importlib.import_module(mod))
        best = None
        for _i in range(a.repeat):
            args, kw = pickle.loads(rec["args"])        # (fresh each time: no memo on an argument helps the next)
            t = time.process_time()
            out = fn(*args, **kw)
            t = time.process_time() - t
            best = t if best is None else min(best, t)
        b = by[rec["spec"]]
        b[0] += 1
        b[1] += best
        if digest(out, []) != rec["digest"]:
            b[2] += 1
            bad += 1
            if bad <= 10:
                print("DIFFERENT", os.path.basename(p))
    for spec, (n, t, w) in sorted(by.items(), key=lambda e: -e[1][1]):
        print(f"{spec:44s} {n:5d} calls {1000 * t:10.2f} ms  {1000 * t / n:8.3f} ms each  {w} different")
    return 1 if bad or not by else 0


def files(root):
    out = {}
    for d, _s, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try:
                st = os.stat(p)
                out[os.path.relpath(p, root)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return out


def session_dirs(jobs):
    """The recorded run's own folders the jobs wrote to (out_dir arguments and the folders of written paths)."""
    import inspect
    got = collections.Counter()
    for r in jobs:
        fn, a = r["fn"], r["args"]
        if a and callable(a[0]):
            fn, a = a[0], a[1:]
        while isinstance(fn, functools.partial):
            fn = fn.func
        try:
            b = inspect.signature(getattr(fn, "__wrapped__", fn)).bind_partial(*a, **r["kwargs"]).arguments
        except (TypeError, ValueError):
            continue
        for k, v in b.items():
            if k == "out_dir" and isinstance(v, str) and os.path.isabs(v):
                got[v] += 1
            elif k == "path" and isinstance(v, str) and os.path.isabs(v):
                got[os.path.dirname(v)] += 1
            elif k == "tex" and isinstance(v, dict) and os.path.isabs(str(v.get("path", ""))):
                got[os.path.dirname(v["path"])] += 1
    dirs = sorted(got, key=len)
    return [d for i, d in enumerate(dirs) if not any(d.startswith(e + os.sep) for e in dirs[:i])]


def pick(cap, want, proc):
    procs = {os.path.basename(p)[5:-4]: p for p in glob.glob(os.path.join(cap, "proc-*.pkl"))}
    count = {}
    for name in procs:
        n = 0
        for p in glob.glob(os.path.join(cap, f"job-{name}-*.pkl")):
            n += want is None or job_kind(load(p)) == want
        count[name] = n
    name = proc or max(count, key=lambda k: (count[k], k))
    return name, load(procs[name]), sorted(glob.glob(os.path.join(cap, f"job-{name}-*.pkl")))


def memory(reset=False):
    """{MB now resident, of it anonymous, the highest since the last reset, malloc's in use and free} (Linux; {} elsewhere)."""
    try:
        with open("/proc/self/status") as f:
            v = dict(l.split(":", 1) for l in f)
        got = {n: int(v[k].split()[0]) >> 10 for n, k in (("rss", "VmRSS"), ("anon", "RssAnon"), ("high", "VmHWM"))}
        try:                        # (glibc's own count: what malloc has handed out, and holds free)
            import ctypes
            m = type("M", (ctypes.Structure,), {"_fields_": [(k, ctypes.c_size_t) for k in "abcdefghij"]})
            fn = ctypes.CDLL(None).mallinfo2
            fn.restype = m
            r = fn()
            got["used"], got["free"] = (r.e + r.h) >> 20, r.i >> 20
        except (AttributeError, OSError):
            pass
        if reset:
            with open("/proc/self/clear_refs", "w") as f:
                f.write("5")
        return got
    except (OSError, KeyError):
        return {}


def python_memory():
    """MB of Python's own small objects in use (sys._debugmallocstats, which writes to stderr alone)."""
    import re
    with tempfile.TemporaryFile() as t:
        sys.stderr.flush()
        old = os.dup(2)
        try:
            os.dup2(t.fileno(), 2)
            sys._debugmallocstats()
            sys.stderr.flush()
        finally:
            os.dup2(old, 2)
            os.close(old)
        t.seek(0)
        m = re.search(rb"# bytes in allocated blocks\s*=\s*([\d,]+)", t.read())
    return int(m.group(1).replace(b",", b"")) >> 20 if m else 0


def child(a):
    """The bench's own process: one recorded process's jobs, in order."""
    tree = os.path.abspath(a.tree)
    os.chdir(os.path.join(tree, "server"))
    name, proc, paths = pick(a.capture, a.kind, a.proc)
    jobs = [load(p) for p in paths]
    if a.only:                  # (the other kinds of this process left out: their leftovers in memory missing too)
        jobs = [r for r in jobs if job_kind(r) == a.kind]
    if a.limit:
        jobs = jobs[a.skip:a.skip + a.limit]
    initargs = list(proc["initargs"])
    old_cache = initargs[0]
    out = os.path.join(a.work, "out")
    pairs = [(old_cache, a.cache)] + [(d, os.path.join(out, str(i))) for i, d in enumerate(session_dirs(jobs))]
    back = [(b, "<%d>" % i) for i, (_a, b) in enumerate(pairs)]
    for _a, b in pairs:
        os.makedirs(b, exist_ok=True)
    initargs = [remap(v, pairs) for v in initargs]
    initargs[1] = True          # (offline)
    import pools
    pools._named_init(proc["pool"], proc["init"], *initargs)
    mem = [memory(True)]
    recs, prof = [], None
    grabbed = grab(a.grab, a.grab_dir, a.grab_max) if a.grab else {}
    if a.profile:
        import cProfile
        prof = cProfile.Profile()
    had = files(out)
    for i, r in enumerate(jobs):
        args, kw = remap(r["args"], pairs), remap(r["kwargs"], pairs)
        t, c = time.perf_counter(), time.process_time()
        if prof:
            prof.enable()
        try:
            got, err = pools._call(r["fn"], args, kw), None
        except Exception as e:
            got, err = None, f"{type(e).__name__}: {e}"
        if prof:
            prof.disable()
        c, t = time.process_time() - c, time.perf_counter() - t
        mem.append(memory(True))
        now = files(out)
        wrote = {}
        for f, st in now.items():
            if had.get(f) != st:
                with open(os.path.join(out, f), "rb") as fh:
                    wrote[f] = hashlib.sha256(fh.read()).hexdigest()[:16]
        had = now
        recs.append({"i": i, "kind": job_kind(r), "cpu": round(c, 4), "wall": round(t, 4), "error": err,
                     "bytes": len(pickle.dumps(got, 5)), "result": digest(got, back), "parts": parts(got, back),
                     "files": dict(sorted(wrote.items()))})
        print(f"{i:4d} {recs[-1]['kind']:22s} {c:8.3f} s  {recs[-1]['result']} {len(wrote)} files "
              f"{mem[-1]} {err or ''}"[:240], flush=True)
    if prof:
        prof.dump_stats(a.profile)
    for spec, c in grabbed.items():
        print(f"grabbed {spec}: {c}")
    import resource
    peak = max([resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, *(m.get("high", 0) for m in mem)])
    mem[-1]["python"] = python_memory()
    if a.held:
        sys.path.append(os.path.dirname(os.path.abspath(__file__)))
        import heldscan
        heldscan.scan(a.held)
    with open(a.out, "w") as f:
        json.dump({"proc": name, "env": a.env, "tree": tree, "peak_mb": peak, "mem": mem,
                   "jobs": recs}, f, indent=1)
    sys.stdout.flush()
    os._exit(0)                 # (the workers' own daemon threads never hold it up)


def run(a):
    work = tempfile.mkdtemp(prefix="jobbench-", dir=a.tmp)
    try:
        cache = os.path.join(work, "cache")
        os.makedirs(cache)
        for n in sorted(os.listdir(a.cache)):
            if n not in (a.drop.split(",") if a.drop is not None else DROP):
                subprocess.run(["cp", "-a", "--reflink=auto", os.path.join(a.cache, n), cache], check=True)
        _name, proc, _paths = pick(a.capture, a.kind, a.proc)
        env = {**{k: v for k, v in os.environ.items() if not k.startswith(("BNGE_", "BNE_"))},
               **{k: remap(v, [(proc["initargs"][0], cache)]) for k, v in proc["env"].items() if k not in SKIP_ENV}}
        builds = sorted(glob.glob(os.path.join(cache, "mapdata", "raw", "cip", "*", "*", "cells")))
        if builds:      # (the map cells' build: the server asks the network for its name; the newest release's kept here)
            env.setdefault("BNE_V2_CIP_BUILD", os.path.basename(os.path.dirname(builds[-1])))
        for kv in a.env:
            k, _, v = kv.partition("=")
            env[k] = v
            if not v:
                env.pop(k)
        env["PYTHONPATH"] = os.path.join(os.path.abspath(a.tree), "server")
        cmd = [sys.executable, os.path.abspath(__file__), "child", os.path.abspath(a.capture), cache, "--out", os.path.abspath(a.out),
               "--work", work, "--tree", a.tree, "--skip", str(a.skip), "--limit", str(a.limit)]
        for k in ("kind", "proc"):
            if getattr(a, k):
                cmd += ["--" + k, getattr(a, k)]
        if a.only:
            cmd.append("--only")
        if a.profile:
            cmd += ["--profile", os.path.abspath(a.profile)]
        if a.held:
            cmd += ["--held", os.path.abspath(a.held)]
        for kv in a.env:
            cmd += ["--env", kv]
        if a.grab:
            cmd += ["--grab-dir", os.path.abspath(a.grab_dir), "--grab-max", str(a.grab_max)]
            for g in a.grab:
                cmd += ["--grab", g]
        code = subprocess.run(cmd, env=env).returncode
        if code:
            return code
        summary(a.out)
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summary(p):
    d = json.load(open(p))
    by = collections.defaultdict(list)
    for j in d["jobs"]:
        by[j["kind"]].append(j)
    for k, js in sorted(by.items(), key=lambda e: -sum(j["cpu"] for j in e[1])):
        print(f"{k:22s} {len(js):4d} jobs {sum(j['cpu'] for j in js):8.2f} CPU s  {sum(bool(j['error']) for j in js)} failed")
    print(f"peak {d['peak_mb']} MB")


def compare(a):
    x, y = json.load(open(a.a)), json.load(open(a.b))
    if [j["kind"] for j in x["jobs"]] != [j["kind"] for j in y["jobs"]]:
        print("NOT COMPARABLE: not the same jobs")
        return 2
    by, bad = collections.defaultdict(lambda: [0, 0.0, 0.0, 0]), 0
    for p, q in zip(x["jobs"], y["jobs"]):
        b = by[p["kind"]]
        b[0] += 1
        b[1] += p["cpu"]
        b[2] += q["cpu"]
        if (p["result"], p["files"], p["error"]) != (q["result"], q["files"], q["error"]):
            b[3] += 1
            bad += 1
            if bad <= 10:
                diff = sorted(f for f in {*p["files"], *q["files"]} if p["files"].get(f) != q["files"].get(f))
                print(f"DIFFERENT job {p['i']} {p['kind']}: result {'same' if p['result'] == q['result'] else 'differs'}, "
                      f"files {diff[:4]}, errors {p['error']} / {q['error']}")
    print(f"{'kind':22s} {'jobs':>5s} {'CPU a':>9s} {'CPU b':>9s} {'change':>8s}  different")
    for k, (n, c, d, w) in sorted(by.items(), key=lambda e: -e[1][1]):
        print(f"{k:22s} {n:5d} {c:9.2f} {d:9.2f} {100 * (d - c) / c if c else 0:+7.1f}%  {w}")
    print(f"peak MB {x['peak_mb']} / {y['peak_mb']}; {'ALL THE SAME' if not bad else '%d DIFFERENT' % bad}")
    failed = sum(bool(j["error"]) for j in x["jobs"])
    if failed:
        print(f"WARNING: {failed} jobs failed in a: they prove nothing")
    return 1 if bad else 0


def listing(a):
    for p in sorted(glob.glob(os.path.join(a.capture, "proc-*.pkl"))):
        name = os.path.basename(p)[5:-4]
        c = collections.Counter(job_kind(load(q)) for q in glob.glob(os.path.join(a.capture, f"job-{name}-*.pkl")))
        print(name, dict(c.most_common()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("run", "child"):
        p = sub.add_parser(c)
        p.add_argument("capture")
        p.add_argument("cache")
        p.add_argument("--out", required=True)
        p.add_argument("--kind")
        p.add_argument("--only", action="store_true", help="only the jobs of --kind")
        p.add_argument("--proc")
        p.add_argument("--skip", type=int, default=0)
        p.add_argument("--limit", type=int, default=0)
        p.add_argument("--env", action="append", default=[], help="K=V; K= removes it")
        p.add_argument("--tree", default=os.path.dirname(HERE))
        p.add_argument("--profile")
        p.add_argument("--held", help="FILE: what the process still holds after its jobs, by owner (heldscan.py)")
        p.add_argument("--drop", help="cache folders not copied, comma separated")
        p.add_argument("--tmp", help="where the working copy goes")
        p.add_argument("--work")
        p.add_argument("--grab", action="append", default=[], help="module:function whose calls are saved")
        p.add_argument("--grab-dir", default="grabbed")
        p.add_argument("--grab-max", type=int, default=200)
    p = sub.add_parser("compare")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("calls")
    p.add_argument("folder")
    p.add_argument("--func")
    p.add_argument("--tree", default=os.path.dirname(HERE))
    p.add_argument("--env", action="append", default=[])
    p.add_argument("--repeat", type=int, default=3)
    p = sub.add_parser("list")
    p.add_argument("capture")
    a = ap.parse_args()
    if a.cmd in ("run", "child", "list"):
        sys.path.insert(0, os.path.join(os.path.abspath(getattr(a, "tree", os.path.dirname(HERE))), "server"))
    sys.exit({"run": run, "child": child, "compare": compare, "list": listing, "calls": calls}[a.cmd](a) or 0)


if __name__ == "__main__":
    main()
