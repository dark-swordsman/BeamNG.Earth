"""A sampling profiler for the running server (debugging): with BNGE_SAMPLE=<path> in the environment, a thread looks
at every other thread's Python stack every INTERVAL_S and, every DUMP_S, writes the most frequent functions (self, and
anywhere in the stack) per thread name to <path>. Cheap enough to leave on during a recorded session (~1 % of a core);
off without the variable. Wall-clock samples: a thread waiting on a lock or in C code that holds the GIL counts too.

BNGE_SAMPLE=cpu:<path> (Linux) weighs each sample by the CPU the thread really used since the last one (its own clock),
so waits count nothing and a long native call counts whole. It writes one line per stack, "<ms>\t<thread>;<frame>;...",
root first, and the process's highest memory with the stacks running then; read with tools/perfcap/cpustacks.py.
"""
import collections
import os
import sys
import threading
import time

INTERVAL_S = 0.01
DUMP_S = 15.0
CPU_S = 1.0                 # the threads' CPU times read this often (a thread's last second before it ends is lost)
TOP = 120
IDLE_THREADS = ("malloc-trim", "watch-parent", "lag-watch", "parent-watch", "warm-read")   # (asleep in C)
IDLE = ("wait", "select", "poll", "_worker", "get", "acquire", "sleep", "accept", "recv", "read", "_run_once")


def _key(code):
    return f"{os.path.basename(code.co_filename)}:{code.co_name}"


def start(path):
    self_n = collections.Counter()
    cum_n = collections.Counter()
    by_thread = collections.Counter()
    cpu_by = collections.Counter()          # CPU seconds by thread name (the threads' own clocks, every CPU_S)
    cpu_last = {}
    names = {}

    tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

    def thread_cpu():
        """Every live thread's CPU since the last call, by name (Linux: /proc/self/task/<tid>/stat)."""
        for th in threading.enumerate():
            nid = getattr(th, "native_id", None)
            try:
                with open(f"/proc/self/task/{nid}/stat") as f:
                    v = f.read().rsplit(")", 1)[1].split()
                c = (int(v[11]) + int(v[12])) / tick
            except (OSError, ValueError, IndexError):
                continue
            cpu_by[th.name.rstrip("0123456789_-")] += c - cpu_last.get(nid, 0.0)
            cpu_last[nid] = c

    def loop():
        last = last_cpu = time.monotonic()
        while True:
            time.sleep(INTERVAL_S)
            for tid, frame in sys._current_frames().items():
                if tid == threading.get_ident():     # (not the caller's: a worker's jobs run on its main thread)
                    continue
                if frame.f_code.co_name in IDLE and frame.f_back is not None and \
                        os.path.basename(frame.f_code.co_filename) in ("threading.py", "selectors.py", "queue.py",
                                                                       "thread.py", "base_events.py", "socket.py"):
                    continue                # an idle thread
                t = names.get(tid)
                if t is None:
                    t = names[tid] = next((th.name for th in threading.enumerate() if th.ident == tid), str(tid))
                tname = t.rstrip("0123456789_-")
                if tname in IDLE_THREADS:
                    continue
                by_thread[tname] += 1
                self_n[(tname, _key(frame.f_code))] += 1
                seen = set()
                f = frame
                while f is not None:
                    k = _key(f.f_code)
                    if k not in seen:
                        seen.add(k)
                        cum_n[(tname, k)] += 1
                    f = f.f_back
            now = time.monotonic()
            if now - last_cpu >= CPU_S:
                last_cpu = now
                thread_cpu()
            if now - last >= DUMP_S:
                last = now
                try:
                    with open(path + ".tmp", "w") as fh:
                        fh.write(f"CPU seconds by thread (process {time.process_time():.1f} s):\n")
                        for t, c in cpu_by.most_common():
                            if c >= 0.05:
                                fh.write(f"  {c:8.1f} s  {t}\n")
                        fh.write(f"\nsamples every {INTERVAL_S * 1000:.0f} ms; busy samples by thread:\n")
                        for t, n in by_thread.most_common():
                            fh.write(f"  {n * INTERVAL_S:8.1f} s  {t}\n")
                        fh.write("\nself (where the thread was):\n")
                        for (t, k), n in self_n.most_common(TOP):
                            fh.write(f"  {n * INTERVAL_S:8.1f} s  {t:12s} {k}\n")
                        fh.write("\ncumulative (anywhere in the stack):\n")
                        for (t, k), n in cum_n.most_common(TOP * 2):
                            fh.write(f"  {n * INTERVAL_S:8.1f} s  {t:12s} {k}\n")
                    os.replace(path + ".tmp", path)
                except OSError:
                    pass

    th = threading.Thread(target=loop, name="sampler", daemon=True)
    th.start()
    return th


JOBS = [None]               # (the CPU mode: this process's job list, <path>.jobs; pools._call writes it)


def job(fn, args, kwargs):
    """fn(*args, **kwargs), and a line of it in the job list: when, its CPU (this thread's, the process's), wall,
    its name and arguments, and a digest of the arrays it returned (the same work done twice shows)."""
    import hashlib
    t0, c0, p0 = time.time(), time.thread_time(), time.process_time()
    out = None
    try:
        out = fn(*args, **kwargs)
        return out
    finally:
        t1, c1, p1 = time.time(), time.thread_time(), time.process_time()
        h = hashlib.sha1()
        for v in out if isinstance(out, tuple) else ():
            if hasattr(v, "tobytes") and hasattr(v, "shape"):
                h.update(v.tobytes())
        try:
            JOBS[0].write(f"{t0:.3f}\t{c1 - c0:.3f}\t{p1 - p0:.3f}\t{t1 - t0:.3f}\t{h.hexdigest()[:10]}\t"
                          f"{getattr(fn, '__name__', fn)}\t{repr(args)[:400]}\t{repr(kwargs)[:200]}\n")
            JOBS[0].flush()
        except (OSError, ValueError):
            pass


def start_cpu(path):
    """start()'s CPU mode: every stack with the CPU its thread used up to it. CPU of threads Python does not know (a
    kernel's own helpers) is the line "[native threads]"."""
    JOBS[0] = open(path + ".jobs", "a")
    spent = collections.Counter()
    last, names = {}, {}
    page = os.sysconf("SC_PAGE_SIZE")
    top = {"rss": 0, "steps": []}

    def stack(frame):
        out = []
        while frame is not None:
            c = frame.f_code
            out.append(f"{os.path.basename(c.co_filename)}:{c.co_qualname}:{frame.f_lineno}")
            frame = frame.f_back
        return ";".join(reversed(out))

    def write():
        known = sum(spent.values())
        with open(path + ".tmp", "w") as fh:
            fh.write(f"#process {time.process_time():.3f}\n#comm {open('/proc/self/comm').read().strip()}\n")
            for rss, stacks in top["steps"][-6:]:
                fh.write(f"#rss {rss / 2**20:.0f} {' || '.join(stacks)}\n")
            fh.write(f"{max(time.process_time() - known, 0.0) * 1000:.1f}\t[native threads]\n")
            for k, v in spent.most_common():
                fh.write(f"{v * 1000:.1f}\t{k}\n")
        os.replace(path + ".tmp", path)

    def loop():
        me = threading.get_ident()
        dumped = time.monotonic()
        while True:
            time.sleep(INTERVAL_S)
            frames = sys._current_frames()
            busy = []
            for tid, frame in frames.items():
                try:
                    now = time.clock_gettime(time.pthread_getcpuclockid(tid))
                except (OSError, OverflowError):
                    continue            # (it ended)
                used = now - last.get(tid, 0.0)
                last[tid] = now
                if used < 0.0:          # (another thread with an ended one's id)
                    used = now
                if used < 1e-4 and tid != me:
                    continue
                if tid not in names:
                    names.update({t.ident: t.name.rstrip("0123456789_-") for t in threading.enumerate()})
                k = names.get(tid, "?") + ";" + ("(sampler)" if tid == me else stack(frame))
                spent[k] += used
                if tid != me:
                    busy.append(k)
            for tid in [t for t in last if t not in frames]:
                del last[tid]
                names.pop(tid, None)
            del frames
            frame = None
            with open("/proc/self/statm") as f:
                rss = int(f.read().split()[1]) * page
            if rss > top["rss"] + 32 * 2**20:
                top["rss"] = rss
                top["steps"].append((rss, busy))
            if time.monotonic() - dumped >= DUMP_S / 3:
                dumped = time.monotonic()
                try:
                    write()
                except OSError:
                    pass

    th = threading.Thread(target=loop, name="sampler", daemon=True)
    th.start()
    return th


def maybe_start(suffix=""):
    """suffix: added to the path (a worker process's own file: blockworker.init gives ".<pid>")."""
    path = os.environ.get("BNGE_SAMPLE")
    if path and path.startswith("cpu:"):
        start_cpu(path[4:] + suffix)
    elif path:
        start(path + suffix)
