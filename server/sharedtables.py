"""Read-only tables in one file every process of the server maps, instead of a private copy each (fork experiment
BNGE_SHARED_TABLES, off by default).

    body = sharedtables.pack("airports", 1, "oa-0123456789ab", meta, {"mid": array, ...})
    path, sha = sharedtables.publish(folder, "airports", 1, "oa-0123456789ab", body)     # the server's main process
    meta, arrays = sharedtables.load(path, sha, "airports", 1, "oa-0123456789ab")         # any process: mapped views

A file: MAGIC, the header's length (<u8), the header (JSON: kind, format, version, meta, each array's dtype, shape and
offset), then the arrays, each at a multiple of ALIGN. Its name is <kind>-f<format>-<version>-<16 hex of its
sha256>.tbl: the source data's version, the format number and the content, so other bytes are always another file and a
published file is never written again. That is what makes it safe to map:

- Atomic: written under a temporary name, then renamed (os.replace).
- A damaged file under the name is replaced. Where another process has it mapped, Windows refuses that: the good copy
  gets a name of its own (a random token after the hash). On Linux whoever mapped the old one keeps its inode.
- load() reads the whole file and compares its sha256 before it maps it; anything wrong raises (OSError, ValueError) and
  the caller takes its old path.
- sweep() removes files nobody published or loaded for KEEP_S (each use sets the file's time). Linux keeps a removed
  file's pages for those who mapped it; Windows refuses to remove a mapped file and it goes at a later sweep. A server
  up for longer whose file is gone starts its next worker on the old path."""
import hashlib
import json
import logging
import mmap
import os
import re
import secrets
import struct
import time

import numpy as np

log = logging.getLogger("earthd.sharedtables")

MAGIC = b"BNGETBL1"
ALIGN = 64
SUFFIX = ".tbl"
KEEP_S = 3 * 86400.0            # s a file nobody used is kept
TMP_KEEP_S = 600.0              # s a temporary file is taken for one being written
OPEN_TRIES, OPEN_WAIT_S = 3, 0.1        # (Windows: a virus scanner or indexer holding a new file)
_WORD = re.compile(r"^[A-Za-z0-9_.]+(-[A-Za-z0-9_.]+)*$")
_NAME = re.compile(r"^[A-Za-z0-9_.]+-f\d+-[A-Za-z0-9_.-]+-[0-9a-f]{16}(-[0-9a-f]{8})?\.tbl(\.[0-9a-f]{16}\.tmp)?$")


def pack(kind, fmt, version, meta, arrays):
    """The file's bytes: meta (JSON) and arrays {name: numpy array} (little-endian, C order). The same input, the same
    bytes."""
    index, blobs, at = {}, [], 0
    for name, a in arrays.items():
        a = np.asarray(a)
        if a.dtype.hasobject:
            raise ValueError(f"{name}: an object array")
        a = np.ascontiguousarray(a, a.dtype.newbyteorder("<")).reshape(a.shape)
        index[name] = [a.dtype.str, list(a.shape), at]
        b = a.tobytes()
        b += b"\0" * (-len(b) % ALIGN)
        blobs.append(b)
        at += len(b)
    head = json.dumps({"kind": kind, "format": int(fmt), "version": version, "meta": meta, "arrays": index, "size": at},
                      separators=(",", ":")).encode()
    head += b" " * (-(len(MAGIC) + 8 + len(head)) % ALIGN)
    return b"".join([MAGIC, struct.pack("<Q", len(head)), head, *blobs])


def _sha_of(f):
    f.seek(0)
    h = hashlib.sha256()
    while True:
        b = f.read(1 << 20)
        if not b:
            return h.hexdigest()
        h.update(b)


def _touch(path):
    try:
        os.utime(path)
    except OSError:
        pass


def _whole(path, sha):
    try:
        with open(path, "rb") as f:
            return _sha_of(f) == sha
    except OSError:
        return False


def _remove(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def publish(folder, kind, fmt, version, body):
    """body (pack's) in folder under its own name: (path, sha256 hex). A whole file already there is used as it is.
    Raises OSError when it cannot be written, ValueError for a kind or version that makes no file name."""
    if not (_WORD.match(kind) and _WORD.match(version)):
        raise ValueError(f"no file name: {kind!r}, {version!r}")
    sha = hashlib.sha256(body).hexdigest()
    base = f"{kind}-f{int(fmt)}-{version}-{sha[:16]}"
    path = os.path.join(folder, base + SUFFIX)
    if _whole(path, sha):
        _touch(path)
        return path, sha
    os.makedirs(folder, exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(8)}.tmp"
    try:
        with open(tmp, "xb") as f:
            f.write(body)
        try:
            os.replace(tmp, path)
        except OSError:
            if _whole(path, sha):       # (another server published the same one meanwhile, and has it open)
                _remove(tmp)
                _touch(path)
                return path, sha
            path = os.path.join(folder, f"{base}-{secrets.token_hex(4)}{SUFFIX}")   # (a damaged one, mapped: Windows)
            os.replace(tmp, path)
    except OSError:
        _remove(tmp)
        raise
    return path, sha


def load(path, sha, kind, fmt, version=None):
    """(meta, {name: read-only array over the mapped file}). Raises OSError (not there, not readable) or ValueError
    (not the bytes published, another kind, format or version). The mapping lives as long as its arrays."""
    for i in range(OPEN_TRIES):
        try:
            f = open(path, "rb")
            break
        except FileNotFoundError:
            raise
        except OSError:
            if i + 1 == OPEN_TRIES:
                raise
            time.sleep(OPEN_WAIT_S)
    with f:
        if _sha_of(f) != sha:       # (read, not through the mapping: the pages stay the system's file cache's)
            raise ValueError(f"{path}: not the published file (sha256 differs)")
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    k = len(MAGIC) + 8
    if m[:len(MAGIC)] != MAGIC:
        raise ValueError(f"{path}: not a table file")
    n = struct.unpack("<Q", m[len(MAGIC):k])[0]
    head = json.loads(m[k:k + n])
    if head["kind"] != kind or head["format"] != fmt or (version is not None and head["version"] != version):
        raise ValueError(f"{path}: {head['kind']} format {head['format']} version {head['version']}")
    if k + n + head["size"] != len(m):
        raise ValueError(f"{path}: {len(m)} bytes")
    arrays = {}
    for name, (dt, shape, at) in head["arrays"].items():
        dt = np.dtype(dt)
        count = 1
        for s in shape:
            count *= s
        arrays[name] = (np.frombuffer(m, dt, count, k + n + at) if count else np.zeros(0, dt)).reshape(shape)
        arrays[name].flags.writeable = False
    _touch(path)
    return head["meta"], arrays


def sweep(folder, keep=()):
    """Remove folder's table files nobody used for KEEP_S and temporary files older than TMP_KEEP_S; never a path of
    keep, never a name that is not ours. Returns how many went."""
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    keep = {os.path.basename(p) for p in keep}
    now, gone = time.time(), 0
    for n in names:
        if n in keep or not _NAME.match(n):
            continue
        p = os.path.join(folder, n)
        try:
            age = now - os.stat(p).st_mtime
        except OSError:
            continue
        if age > (TMP_KEEP_S if n.endswith(".tmp") else KEEP_S):
            gone += _remove(p)
    return gone
