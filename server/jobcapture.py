"""Fork diagnostic (BNGE_JOB_CAPTURE=<folder>, unset: nothing is loaded or written): every worker job's function and
arguments, and each process's initializer and environment, written as they start, for tools/jobbench.py to run again
alone. The files are pickles: read only ones you recorded yourself."""
import itertools
import os
import pickle
import time

DIR = os.environ.get("BNGE_JOB_CAPTURE", "")
_n = itertools.count()
_proc = [None]


def _write(name, rec):
    try:
        data = pickle.dumps(rec, protocol=4)
        tmp = os.path.join(DIR, name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(DIR, name))
    except Exception:           # (a diagnostic never fails a job)
        pass


def process(pool, init, initargs):
    """(pools._named_init, in the worker) This process serves pool, set up by init(*initargs)."""
    os.makedirs(DIR, exist_ok=True)
    _proc[0] = f"{pool.replace(' ', '-')}-{os.getpid()}"
    args = tuple(initargs)
    try:
        pickle.dumps(args)
    except Exception:           # (the block pools' queue of roads to plan ahead cannot be written: none)
        args = tuple(a if isinstance(a, (str, int, float, bool, type(None), tuple, list, dict)) else None for a in args)
    env = {k: v for k, v in os.environ.items() if k.startswith(("BNGE_", "BNE_")) and k != "BNGE_JOB_CAPTURE"}
    _write(f"proc-{_proc[0]}.pkl", {"pool": pool, "init": init, "initargs": args, "env": env, "t": time.time()})


def job(fn, args, kwargs):
    """(pools._call, in the worker) A job about to run."""
    if _proc[0] is not None:
        _write(f"job-{_proc[0]}-{next(_n):05d}.pkl", {"t": time.time(), "fn": fn, "args": args, "kwargs": kwargs})
