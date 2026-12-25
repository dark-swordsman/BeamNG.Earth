"""The roads layer as mapdata.MapData._decoded_layer leaves it, kept on disk for the server's other processes and the
next run: a cell's roads with OpenStreetMap's road, rail and lane tags joined, the level ways promoted, the merged highways'
lane sections split out and the bends rounded (roadsmooth.py). Every process made them again for each cell it read
(~20 ms of thread CPU a city cell, the lane sections and the rounding 0.9 of it: 752 decodes, 17 CPU-s of a first visit
to York PA across its processes, 4.7 s of them in the process whose first graded block everything waited for;
2026-11-12), and none of it was shared.

One folder per cell beside the layer's mirrored arrays (<cache>/mapdata-mirror/.../<y>.dec: the arrays in one zstd
frame and an "ok" marker; counted and cut back with the mirror, mapdata.prune_mirror). The marker's first line is the key: this
format, the code (revisit.code_key: any change of the server's modules or its native module makes them again), the
layer file's stamp (size and time), the tag data's versions and the modules' switches. Its JSON holds the arrays'
table, the attribute and rule names in the layer's own order, the object columns (the joined tags: None, strings,
numbers, lists, tuples, dicts, numpy scalars and arrays, each given back as its own type), the state kept on the layer
(the tag nodes, the lane sections' joints), and the neighbour
cells the lane sections read with their files' stamps (checked again at each read).

Only a complete layer is kept: nothing it read failed (revisit.thread_faults unchanged), every neighbour cell was read,
and it holds nothing this file cannot give back exactly (an unknown value type, an attribute on the layer this file
does not know: not kept, made again as before). A read gives arrays of its own (copies, writable: as a decode's).

BNGE_SHARED_LAYERS=1 (a fork experiment, mapdata.SHARED_LAYERS): the arrays uncompressed in RAW instead (mapdata._pack),
and a read gives them as read-only views of its mapping, one copy for every process that reads the cell (a file of at
most mapdata.MIRROR_SMALL: copies). Their crc32 is in the marker, checked at a process's first read of a file. Its layers have a key of their
own, so each way only reads what it wrote."""
import io
import json
import logging
import os
import threading
import time
import weakref
import zlib

import numpy as np

import jobtrace
import laneparts
import layerstats
import mapgeom
import textcodes

log = logging.getLogger("earthd.roadlayercache")

ON = os.environ.get("BNE_ROADS_DEC", "on") not in ("off", "0", "false")
FORMAT = 2                  # (2: the OSM road tags' build in the key, joined at the decode: mapdata roads 10)
# kept on the layer beside its arrays (_lane_section_joints: lanesections' joints as the split made them, before
# the bends were rounded: read from the rounded lines instead, a slip road's mouth stood elsewhere and one building of
# an I-83 tile was cut differently, 2026-11-12)
STATE = ("_lanes_built", "_rails_built", "_osm_built", "_rail_nodes", "_sign_nodes", "_road_revision",
         "_lane_section_joints")
MEMOS = ("_xy_in", "_centres", "_boxes", "_boxes_in", "_ll_boxes", "_lonlat_boxes", "_feature_boxes", "_ecef",
         "_id_pos", "_id_index", "_ids_at")      # pure in the arrays, made again when asked for: not kept
FIELDS = ("layer", "ids", "kind", "part_off", "ring_off", "coord_off", "lonlat", "en", "own", "clipped", "attrs", "rules")
_T = "\x00t"                # the marks in the JSON: a tuple,
_A = "\x00a"                # a numpy array [dtype, shape, its bytes in hex],
_S = "\x00s"                # a numpy scalar [dtype, its bytes in hex],
_D = "\x00d"                # a dict with keys that are not strings [[key, value], ...]
_MARKS = (_T, _A, _S, _D)


class Unkept(Exception):
    """The layer holds something that cannot be given back exactly."""


def _enc(v):
    t = type(v)
    if v is None or t in (str, int, float, bool):
        return v
    if t is list:
        return [_enc(x) for x in v]
    if t is tuple:
        return {_T: [_enc(x) for x in v]}
    if t is dict:
        if any(type(k) is not str or k in _MARKS for k in v):
            return {_D: [[_enc(k), _enc(x)] for k, x in v.items()]}
        return {k: _enc(x) for k, x in v.items()}
    if t is np.ndarray and not v.dtype.hasobject:
        return {_A: [np.lib.format.dtype_to_descr(v.dtype), list(v.shape), np.ascontiguousarray(v).tobytes().hex()]}
    if isinstance(v, np.generic) and not v.dtype.hasobject:
        return {_S: [np.lib.format.dtype_to_descr(v.dtype), v.tobytes().hex()]}
    raise Unkept(t.__name__)


def _array_value(spec, scalar):
    """A marked NumPy value in an object column or retained layer state."""
    if scalar:
        descr, hx = spec
    else:
        descr, shape, hx = spec
    raw = bytes.fromhex(hx)
    a = np.frombuffer(raw, np.lib.format.descr_to_dtype(descr if isinstance(descr, str) else [tuple(x) for x in descr]))
    return a[0] if scalar else a.reshape(shape).copy()


def value(v):
    """The value _enc(v) was made from (its JSON read back)."""
    if type(v) is list:
        return [value(x) for x in v]
    if type(v) is dict:
        if len(v) == 1:
            (k, x), = v.items()
            if k == _T:
                return tuple(value(y) for y in x)
            if k == _D:
                return {value(a): value(b) for a, b in x}
            if k in (_A, _S):
                return _array_value(x, k == _S)
        return {k: value(x) for k, x in v.items()}
    return v


def _shared():
    import mapdata          # (mapdata imports this module where it calls it)
    return mapdata.SHARED_LAYERS


def key(code, stamp, rails, lanes, switches, osm):
    """The key of a decode: the code, the layer file's stamp, the rail / lane / OSM road tags' builds it joined, the
    switches."""
    return json.dumps([(f"{FORMAT}raw" if _shared() else FORMAT) if not textcodes.ON else f"{FORMAT}{'raw' if _shared() else ''}-codes", *(("lanes",) if laneparts.ON else ()), code, stamp, rails, lanes, switches, osm], sort_keys=True)


def encode(f):
    """(arrays {name: ndarray}, meta dict) of Features f, or raises Unkept."""
    # (not kept, not refused: _bnge_joinev / _bnge_ctx, the decode's join evidence and lane-section context for the
    # decision archive, tq557 D3 S3/S4: a restored layer has none, its archive lookups miss)
    extra = set(f.__dict__) - set(FIELDS) - set(STATE) - set(MEMOS) - {"_bnge_gradesep", "_bnge_neighbours", "_bnge_cell",
                                                                       "_bnge_joinev", "_bnge_ctx"}
    if extra:
        raise Unkept("state " + ",".join(sorted(extra)))
    arrays, objs, sets = {}, {}, {}
    for name in ("ids", "kind", "part_off", "ring_off", "coord_off", "lonlat", "en", "own", "clipped"):
        v = getattr(f, name)
        if v is not None:
            if not isinstance(v, (np.ndarray, textcodes.Text)):
                raise Unkept(name)
            arrays["f." + name] = v
    for k, v in f.attrs.items():
        if isinstance(v, laneparts.Parts):
            own, sets["a." + k] = laneparts.parts("a." + k, v)
            arrays.update(own)
            continue
        if not isinstance(v, (np.ndarray, textcodes.Text)):
            raise Unkept("attr " + k)
        if v.dtype.hasobject:
            if v.ndim != 1:
                raise Unkept("attr " + k)
            # (its values that are not None, at their rows: most joined tag columns are None all the way down, and
            # a value per row was 7 of a big cell's 16 ms to read back)
            vals = v.tolist()
            at = [i for i, x in enumerate(vals) if x is not None]
            objs[k] = {"n": len(vals), "at": at, "v": [_enc(vals[i]) for i in at]}
        else:
            arrays["a." + k] = v
    for k, r in f.rules.items():
        for col in ("feature", "value", "start", "end"):
            v = getattr(r, col)
            if not isinstance(v, (np.ndarray, textcodes.Text)) or v.dtype.hasobject:
                raise Unkept(f"rule {k}.{col}")
            arrays[f"r.{k}.{col}"] = v
    state = {}
    for k in STATE:
        if k in f.__dict__:
            state[k] = _enc(f.__dict__[k])
    meta = {"layer": f.layer, "attrs": list(f.attrs), "rules": list(f.rules), "objs": objs, "state": state}
    arrays, coded = textcodes.parts(arrays)
    if coded:
        meta["text"] = coded
    if sets:
        meta["lanes"] = sets
    return arrays, meta


def _joined(arrays, meta):
    """encode's arrays with the columns it took apart whole again."""
    return laneparts.joined(textcodes.joined(arrays, meta.get("text")), meta.get("lanes"))


def decode(arrays, meta, copy=True):
    """The Features of encode's (arrays, meta): arrays of its own (copy=False: arrays as they are)."""
    import fast
    fast.require(664, "road_cache_items")

    if copy:            # (copies: writable, not the file's mapping)
        arrays = {k: np.array(a) for k, a in arrays.items()}
    own = _joined(arrays, meta).get
    f = mapgeom.Features(meta["layer"], own("f.ids"), own("f.kind"), own("f.part_off"), own("f.ring_off"),
                         own("f.coord_off"), own("f.lonlat"), own("f.en"), own("f.own"), own("f.clipped"))
    for k in meta["attrs"]:
        if k in meta["objs"]:
            o = meta["objs"][k]
            if textcodes.EMPTY and not o["at"]:
                f.attrs[k] = textcodes.empty(int(o["n"]))
                continue
            col = np.full(int(o["n"]), None, object)
            fast._ef.road_cache_items(col, o["at"], o["v"], _array_value)
            f.attrs[k] = col
        else:
            f.attrs[k] = own("a." + k)
    for k in meta["rules"]:
        f.rules[k] = mapgeom.RuleTable(*(own(f"r.{k}.{col}") for col in ("feature", "value", "start", "end")))
    state = meta["state"]
    fast._ef.road_cache_items(f.__dict__, state.keys(), state.values(), _array_value)
    return f


BLOB = "roads.zst"          # the arrays' bytes one after another, one zstd frame (level 1: a city cell's 2.6 MB of
RAW = "roads.bin"           # (or mapped, BNGE_SHARED_LAYERS: the arrays as they are, mapdata._pack)
LEVEL = 1                   # coordinates and fixed-width strings in ~0.4 MB; mapped files would be the layer again on disk)


def _ef():
    import fast
    fast.require(171, "zstd_pack")
    return fast._ef


def _blob(arrays):
    """(table [[name, dtype, shape, offset]], bytes) of arrays."""
    table, parts, off = [], [], 0
    for n, a in arrays.items():
        a = np.ascontiguousarray(a) if a.ndim else a
        table.append([n, np.lib.format.dtype_to_descr(a.dtype), list(a.shape), off])
        parts.append(a.tobytes())
        off += a.nbytes
    return table, b"".join(parts)


def _unblob(table, raw):
    out = {}
    for n, descr, shape, off in table:
        dt = np.lib.format.descr_to_dtype(descr if isinstance(descr, str) else [tuple(x) for x in descr])
        count = int(np.prod(shape)) if shape else 1
        if off + count * dt.itemsize > len(raw):
            raise ValueError(f"{n} past the end")
        out[n] = np.frombuffer(raw, dt, count, off).reshape(shape)
    return out


def load(d, want, stamp_of):
    """The Features kept in folder d under key want, or None. stamp_of(cell string) -> the stamp now of a neighbour
    cell's layer file (None: not there)."""
    t0 = time.perf_counter() if jobtrace.ON else None
    try:
        with open(os.path.join(d, "ok"), encoding="utf-8") as fh:
            got, head = fh.readline().rstrip("\n"), fh.read()
        if got != want:
            return None
        head = json.loads(head)
        for cell, stamp in head["meta"]["ctx"]:
            if stamp_of(cell) != stamp:
                return None
        if head.get("raw"):
            with layerstats.span("r-read"):
                arrays = _mapped(os.path.join(d, RAW), head)
            if arrays is None:
                return None
            with layerstats.span("r-make"):
                f = decode(arrays, head["meta"], copy=False)
            os.utime(os.path.join(d, "ok"))
            if t0 is not None:
                jobtrace.ms_rlc(time.perf_counter() - t0, head["size"])
            return f
        with layerstats.span("r-read"), open(os.path.join(d, BLOB), "rb") as fh:
            z = fh.read()
        with layerstats.span("r-unpack"):
            raw = _ef().zstd_unpack(z, int(head["size"]))
        del z
        if len(raw) != int(head["size"]):
            return None
        with layerstats.span("r-make"):
            f = decode(_unblob(head["arrays"], raw), head["meta"])
        os.utime(os.path.join(d, "ok"))             # (read: the last to go, as the mirror's)
        if t0 is not None:
            jobtrace.ms_rlc(time.perf_counter() - t0, head["size"])
        return f
    except FileNotFoundError:
        return None
    except Exception as e:          # (damaged, or of another build's shape: made again)
        log.debug("road layer %s: not read: %s: %s", d, type(e).__name__, e)
        return None


_checked = {}               # RAW path -> (inode, mtime, crc) of the file whose crc this process checked


def _mapped(path, head):
    """{name: array} of a RAW file, views of its mapping (mapdata._unpack), or None when it is not the one its marker was
    written with."""
    import mapdata
    # (one mapping whatever is a view of it: every array of a file worth one, else none)
    small = head["size"] if head["size"] <= mapdata.MIRROR_SMALL else 0
    arrays = mapdata._unpack(path, head["arrays"], small)
    st = os.stat(path)
    now = (st.st_ino, st.st_mtime_ns, head["crc"])
    if st.st_size != head["size"]:
        return None
    if _checked.get(path) != now:
        with open(path, "rb") as fh:        # (read, not through the mapping: only the pages used come into this process)
            if zlib.crc32(fh.read()) != head["crc"]:
                return None
        if len(_checked) > 8192:
            _checked.clear()
        _checked[path] = now
    return arrays


def has(d, want):
    """Is a layer kept in folder d under key want (its marker's first line, and its BLOB there: an eviction cut short
    leaves the marker without it, and a marker alone kept the layer from being written again: Codex r2 P2 on our take
    of #1660)?"""
    try:
        with open(os.path.join(d, "ok"), encoding="utf-8") as fh:
            if fh.readline().rstrip("\n") != want:
                return False
        return os.path.isfile(os.path.join(d, RAW if _shared() else BLOB))
    except OSError:
        return False


def store(d, want, f, ctx):
    """Features f written to folder d under key want (ctx: [(neighbour cell string, its file's stamp)]): the bytes
    written, or 0 when it is not kept."""
    got = _prepare(d, want, f, ctx)
    return _write(*got) if got is not None else 0


def _prepare(d, want, f, ctx):
    """store's part that reads f (its arrays' bytes copied, its table and meta): (d, want, table, raw, meta) or None
    when it is not kept."""
    try:
        arrays, meta = encode(f)
    except Unkept as e:
        log.debug("road layer %s: not kept: %s", d, e)
        layerstats.unkept(str(e))
        return None
    meta["ctx"] = [[c, s] for c, s in ctx]
    try:
        if _shared():
            import mapdata
            buf = io.BytesIO()
            table, raw = mapdata._pack(buf, arrays)[0], buf.getbuffer()
            return d, want, table, raw, meta
        table, raw = _blob(arrays)
    except Exception as e:
        log.debug("road layer %s: not written: %s: %s", d, type(e).__name__, e)
        return None
    return d, want, table, raw, meta


def _write(d, want, table, raw, meta):
    """store's part that writes (the frame packed, the folder renamed into place): the bytes written, or 0."""
    try:
        shared = isinstance(raw, memoryview)        # (_prepare's, BNGE_SHARED_LAYERS: written as it is)
        z = raw if shared else bytes(_ef().zstd_pack(raw, LEVEL))
        head = {"arrays": table, "size": len(raw), "meta": meta}
        if shared:
            head.update(raw=1, crc=zlib.crc32(raw))
        # (another key's, or another process's of the same: moved aside whole by the publish, never deleted here;
        # only the root process's pruner deletes in the mirror, mapdata._MirrorTmp)
        import mapdata
        with mapdata._MirrorTmp(d) as t:
            with t.open(RAW if shared else BLOB) as fh:
                fh.write(z)
            with t.open("ok", text=True) as fh:
                fh.write(want + "\n" + json.dumps(head))
            return len(z) if t.publish() else 0
    except Exception as e:
        log.debug("road layer %s: not written: %s: %s", d, type(e).__name__, e)
        return 0


# The writes on a thread of their own (2026-11-21, road waits): a cell's decode handed its layer to the tiles waiting for
# it only once the layer was packed and written, and on a first visit's busy disk that was most of the wait of a road
# tile's neighbour reads (26 of a Newark tile's 65 s in the writes). What the write reads of the layer is copied before
# the decode returns (_prepare); the pack, the files and the rename follow. A write not done when the process ends is
# lost: the layer is decoded again next time, as before. BNE_ROADS_DEC_ASYNC=off: written before the decode returns.
ASYNC = os.environ.get("BNE_ROADS_DEC_ASYNC", "on") not in ("off", "0", "false")
PENDING_MAX = 16            # writes queued at most (~2.6 MB a city cell's; past it the decode writes its own)
_queue = []
_writing = []               # (folder, key) of the write the writer thread is at
_after = {}                 # (folder, key) -> [functions to call once its write is over] (after)
_cv = threading.Condition()
_busy = [0]
_thread = []


# BNGE_LAYER_ADOPT=1 (a fork experiment, with BNGE_SHARED_LAYERS): the process that made a layer goes over to the file it
# wrote once it is there, as every process that reads it does: its arrays then are views of the mapping, one copy for all,
# and its own are let go. Only an array still the one that was written is replaced.
ADOPT = os.environ.get("BNGE_LAYER_ADOPT", "0") == "1"


def _columns(f):
    """(name in the file, array) of each of f's arrays that encode keeps as arrays."""
    for name in ("ids", "kind", "part_off", "ring_off", "coord_off", "lonlat", "en", "own", "clipped"):
        yield "f." + name, getattr(f, name)
    for k, v in list(f.attrs.items()):
        yield "a." + k, v
    for k, r in list(f.rules.items()):
        for col in ("feature", "value", "start", "end"):
            yield f"r.{k}.{col}", getattr(r, col)


def _adopt(got, own):
    """The layer _prepare read (own: its weakref, its arrays then) reads the file _write made of it from now on."""
    d, _want, table, raw, meta = got
    f, had = own[0](), own[1]
    if f is None:
        return False
    try:
        arrays = _mapped(os.path.join(d, RAW), {"arrays": table, "size": len(raw), "crc": zlib.crc32(raw)})
        if arrays is None:
            return False
        new = _joined(arrays, meta)
        for name, v in list(_columns(f)):
            to = new.get(name)
            if to is None or had.get(name) is not v or to.dtype != v.dtype or to.shape != v.shape:
                continue
            what, _, k = name.partition(".")
            if what == "f":
                setattr(f, k, to)
            elif what == "a":
                f.attrs[k] = to
            else:
                k, _, col = k.rpartition(".")
                setattr(f.rules[k], col, to)
        return True
    except Exception as e:          # (its own arrays stay)
        log.debug("road layer %s: not adopted: %s: %s", d, type(e).__name__, e)
        return False


def store_later(d, want, f, ctx, on_written=None):
    """store, its write on the writer thread (ASYNC; on_written(bytes) after it). The bytes written when written here
    (not ASYNC, or the queue full), else 0."""
    got = _prepare(d, want, f, ctx)
    if got is None:
        return 0
    own = (weakref.ref(f), dict(_columns(f))) if ADOPT and _shared() else None
    with _cv:
        if ASYNC and len(_queue) < PENDING_MAX:
            _queue.append((got, on_written, own))
            if not _thread or not _thread[0].is_alive():
                t = threading.Thread(target=_writer, daemon=True, name="roads-dec-write")
                _thread[:] = [t]
                t.start()
            _cv.notify()
            return 0
    size = _write(*got)
    if size and own:
        _adopt(got, own)
    if size and on_written is not None:
        on_written(size)
    return size


def _writer():
    while True:
        with _cv:
            while not _queue:
                _cv.wait()
            got, on_written, own = _queue.pop(0)
            _busy[0] += 1
            _writing.append(got[:2])
        try:
            size = _write(*got)
            if size and own:
                _adopt(got, own)
            own = None
            if size and on_written is not None:
                on_written(size)
        except Exception as e:      # (never the writer's end)
            log.debug("road layer write: %s: %s", type(e).__name__, e)
        finally:
            with _cv:
                _busy[0] -= 1
                _writing.remove(got[:2])
                calls = _after.pop(got[:2], ())
                _cv.notify_all()
            for fn in calls:
                try:
                    fn()
                except Exception as e:
                    log.debug("road layer write's end: %s: %s", type(e).__name__, e)


def after(d, want, fn):
    """Call fn() once this process's write of folder d under key want is over, on the writer thread; at once, here, when
    none is queued or being written (written already, or never)."""
    with _cv:
        if (d, want) in _writing or any(g[0] == d and g[1] == want for g, *_x in _queue):
            _after.setdefault((d, want), []).append(fn)
            return False
    fn()
    return True


def flush(timeout=None):
    """Wait for the queued writes (tests, a clean exit); True when none is left."""
    import time
    end = None if timeout is None else time.monotonic() + timeout
    with _cv:
        while _queue or _busy[0]:
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                return False
            _cv.wait(left)
    return True


def pending(d, want):
    """Is a write of folder d under key want queued or being written in this process?"""
    with _cv:
        return any(g[0] == d and g[1] == want for g, *_x in _queue)
