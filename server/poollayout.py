"""Fork experiment: how many worker processes the server starts, chosen by the memory limit or by hand, apart from the
memory tier (the small tier's fewer processes come with a plainer picture; these do not).

BNGE_LAYOUT unset     as before.
BNGE_LAYOUT=asis      --workers and --road-processes taken as written, also when equal to the default (machine_profile
                      raised those); --workers written: no far-tile burst.
BNGE_LAYOUT=fit       asis, and fewer processes where the limit (--max-ram-gb) has no room for all of them at work with
                      caches of a useful size (memcaps.need_mb): FIT_STEPS in order until they fit. A second block
                      process is kept before a third road process.
BNGE_LAYOUT=fit-bld   fit, but the far buildings' process goes after a third road process and a second far one: in the road
                      processes its jobs wait behind the first road tiles, over 300 s in Tokyo (2 building jobs done in
                      five minutes; 129 in one minute with the process).
BNGE_LAYOUT=fit-roads the first version of fit: a third road process kept before a second block process, and more
                      memory left free (FITS).
BNGE_LAYOUT=block=1,road=3,far=1,farbld=0,late=1,photo=0
                      asis, and these counts by hand; a kind not named as before. farbld=0: its jobs go to the road
                      processes, after the road tiles. block=1: one process for both lanes.

An option written on the command line is never changed. fit and a hand-made layout are for the desktop tier: the smaller
tiers have layouts of their own. Which process runs a job changes when it runs, never what it makes."""
import logging
import os

import earthargs
import memcaps

log = logging.getLogger("earthd.poollayout")

MODE = os.environ.get("BNGE_LAYOUT", "").strip().lower()
# (kind, processes): each step lowers one kind to that many. late stays: it completes what was built before its lidar came
_FIRST = (("late", 1), ("block", 2), ("photo", 0), ("far", 2), ("farbld", 0), ("road", 3), ("far", 1))
FIT_STEPS = _FIRST + (("road", 2), ("block", 1), ("road", 1))
ROADS_STEPS = _FIRST + (("block", 1), ("road", 2), ("road", 1))
BLD_STEPS = tuple(x for x in _FIRST if x != ("farbld", 0)) + (("road", 2), ("farbld", 0), ("block", 1), ("road", 1))
# The part of the limit left free when a layout is judged. Four cold drives at 8 GB (one place, one PC) peaked at 94-101 %
# of what the division had handed out, its own 8 % (memcaps.HEADROOM) not counted: so 5 % is enough to say "it fits". The
# division keeps its 8 %: a layout let in by this still gets no more memory than before.
FIT_HEADROOM = 0.05
# fit-bld: none. need_mb is from before the switches that make a process smaller: what it calls 8,088 MB with none left
# free (2 block, 2 road, 1 far, the building process, late) peaked at 5,417 MB in Tokyo.
FITS = {"fit": (FIT_STEPS, FIT_HEADROOM), "fit-bld": (BLD_STEPS, 0.0),
        "fit-roads": (ROADS_STEPS, memcaps.HEADROOM)}
LEAST = {"block": 1, "road": 1, "far": 1, "farbld": 0, "late": 0, "photo": 0}
OPTION = {"road": "road_processes", "far": "workers"}


def kept(args, name):
    """Is option name written on the command line, and to be taken as it is?"""
    return bool(MODE) and isinstance(getattr(args, name, None), earthargs.Given)


def by_hand(text):
    """{kind: processes} of a hand-made layout; what cannot be read is left out, said in the log."""
    out = {}
    for part in text.split(","):
        kind, _, n = part.partition("=")
        kind = kind.strip()
        if kind in LEAST and n.strip().isdigit():
            out[kind] = max(LEAST[kind], int(n))
        else:
            log.warning("process layout: %r not understood (BNGE_LAYOUT)", part)
    return out


def fit(limit_mb, layout, fixed=(), mode="fit"):
    """layout ({kind: processes}) lowered step by step (FITS[mode]) until it fits limit_mb; the kinds in fixed stay.
    Pure."""
    steps, headroom = FITS[mode]
    out = dict(layout)
    for kind, n in steps:
        if memcaps.need_mb(limit_mb, out, headroom) <= limit_mb:
            break
        if kind not in fixed and out.get(kind, 0) > n:
            out[kind] = n
    return out


def choose(limit_mb, layout, fixed=(), mode=None):
    """The layout for mode (MODE), from the one the machine would have."""
    mode = MODE if mode is None else mode
    if mode in ("", "asis"):
        return dict(layout)
    if mode in FITS:
        return fit(limit_mb, layout, fixed, mode) if limit_mb else dict(layout)
    # (a kind the machine or an option has none of stays off; one written as an option stays as written)
    return {**layout, **{k: n for k, n in by_hand(mode).items() if k not in fixed and k in layout}}


def apply(args, limit_mb, layout):
    """(earthd main_async, the desktop tier, before a pool is made) args and the returned layout set to the choice."""
    fixed = {k for k, name in OPTION.items() if kept(args, name)}
    got = choose(limit_mb, layout, fixed)
    if got.get("road"):
        args.road_processes = got["road"]
    if got.get("far") and got != layout:        # (a smaller or hand-made layout: no far-tile burst beside it)
        args.workers = args.far_max = got["far"]
    need = memcaps.need_mb(limit_mb, got, FITS.get(MODE, FITS["fit"])[1]) if limit_mb else 0.0
    log.log(logging.WARNING if limit_mb and need > limit_mb else logging.INFO,
            "process layout (%s): %s; needs %.0f MB of %.0f (the machine's own: %s)", MODE,
            ", ".join(f"{k} {n}" for k, n in got.items()), need, limit_mb or 0,
            ", ".join(f"{k} {n}" for k, n in layout.items()))
    return got
