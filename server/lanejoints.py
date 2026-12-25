"""The lane sections' joints of a cell's roads (lanesections._joint_specs), shared by the server's processes for one run
(BNGE_LANE_JOINTS=1, off by default).

A roads layer's lane split asks its neighbour cells for the joints a slip road ends at, and for nothing else of them
(mapdata._lane_joints). Every process read, tag-joined and lane-joined the neighbours again for them: 18 of the 34 tag
joins of 16 cold downtown Chicago layers, two fifths of the making. A cell's joints are written here by whichever comes
first, its own making or a neighbour's asking, in this run's folder (xproc.run_dir: <cache>/lanejoints/<run>, gone with
the runs before it), one small JSON file per cell.

The file's first line is the key: this format, the code (revisit.code_key), the cell's file stamp, the builds of the
lane tags and of OpenStreetMap's road tags joined, the switches. Only joints of a whole read are put here (the caller's
question: mapdata.MapData._joints_put); a missing, damaged or other key's file is made as before."""
import json
import logging
import os
import threading

import roadlayercache
import xproc

log = logging.getLogger("earthd.lanejoints")

FORMAT = 1
_dirs = {}
_lock = threading.Lock()


def folder(cache_dir):
    """This run's folder of joints in cache_dir (made once a process)."""
    k = (cache_dir, os.environ.get("BNGE_ROADZ_SESSION"))      # (xproc.RUN_ENV, by its name: test_plan_neutral)
    with _lock:
        d = _dirs.get(k)
        if d is None:
            d = _dirs[k] = xproc.run_dir(os.path.join(cache_dir, "lanejoints"))
        return d


def key(code, stamp, lanes, osm, switches):
    return json.dumps([FORMAT, code, stamp, lanes, osm, switches], sort_keys=True)


def path(d, cell):
    return os.path.join(d, str(cell).replace("/", "_") + ".json")


def get(p, want):
    """The joints kept in file p under key want (their own order, types and values), or None."""
    try:
        with open(p, encoding="utf-8") as fh:
            if fh.readline().rstrip("\n") != want:
                return None
            got = roadlayercache.value(json.loads(fh.read()))
        return got if type(got) is dict else None
    except FileNotFoundError:
        return None
    except Exception as e:          # (damaged: made again)
        log.debug("lane joints %s: not read: %s: %s", p, type(e).__name__, e)
        return None


def put(p, want, joints):
    """Keep joints in file p under key want (written aside, renamed into place). True when written."""
    tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        text = json.dumps(roadlayercache._enc(joints))
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(want + "\n" + text)
        os.replace(tmp, p)
        return True
    except (OSError, roadlayercache.Unkept, ValueError, TypeError) as e:
        log.debug("lane joints %s: not written: %s: %s", p, type(e).__name__, e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
