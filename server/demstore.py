"""Decoded elevation tiles in uncompressed files every process of the server maps read-only, instead of a private 1 MB
copy each (fork experiment BNGE_SHARED_DEM, off by default). Beside the packed mirror (dem.MIRROR_ZSTD), which stays the
lasting copy: a tile read or written there is put here too, and the next process maps it.

    a = demstore.load(folder, ident, max_age_s)         # the mapped tile, or None
    a = demstore.publish(folder, ident, tile, made)     # tile written and mapped back, or None (kept private, as before)

ident is the tile's path in the packed mirror: decoder version, mirror generation, source release, filters, z/x/y. A file:
the float32 values (little-endian), then TRAILER (magic, sha256 of ident, when the tile was made, crc32, size). It is
written under a temporary name and linked to its own, never written again and never replaced while it is whole:

- cut short, damaged, or another tile's: removed and made again. The crc is checked at a process's first read of a file.
- the disk full or not writable: None, and no more writes for RETRY_S. A tile is then private, as without the switch.
- at most STORE_MB, the least recently read out first (every writer looks after STORE_MB / 16 of its own writes). On Linux
  whoever mapped a removed file keeps its pages. Windows (not tested): opened with delete sharing; a file it will not
  remove stays for a later look. A read-only file mapping takes no commit charge there."""
import hashlib
import logging
import mmap
import os
import shutil
import struct
import threading
import time
import zlib

import numpy as np

import revisitpack

log = logging.getLogger("earthd.demstore")

ON = os.environ.get("BNGE_SHARED_DEM", "0") == "1"
SUBDIR = os.path.join("decoded", "shared")      # (under dem/: counted, evicted and cleared with it, cache.MANAGED)
SUFFIX = ".f32m"
TILE = 512
NBYTES = TILE * TILE * 4
MAGIC = b"BNGEDEM1"
TRAILER = struct.Struct("<8s32sdII8x")          # magic, sha256(ident), made (s), crc32, NBYTES
SIZE = NBYTES + TRAILER.size
STORE_MB = 1024.0                               # (a 30 km drive reads ~1.1 GB of decoded tiles: dem.py)
MIN_FREE_MB = 2048.0                            # nothing written with less room than this on the disk
RETRY_S = 60.0
TMP_KEEP_S = 600.0
TOUCH_S = 60.0                                  # a file's last use written at most this often
_lock = threading.Lock()
_checked = {}                                   # name -> inode whose crc this process checked
_written = [None]                               # bytes since this process last looked at the store's size
_off_until = [0.0]


def _name(ident):
    return hashlib.sha256(ident.encode()).hexdigest()[:40] + SUFFIX


def _remove(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def load(folder, ident, max_age_s):
    """ident's tile, a read-only view of its mapped file, or None (none, too old, or no whole file)."""
    name = _name(ident)
    path = os.path.join(folder, name)
    try:
        fd = revisitpack._open_read(path)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        good = st.st_size == SIZE
        if good:
            m = mmap.mmap(fd, SIZE, access=mmap.ACCESS_READ)
            magic, sha, made, crc, n = TRAILER.unpack(m[NBYTES:])
            good = magic == MAGIC and n == NBYTES and sha == hashlib.sha256(ident.encode()).digest()
        if good and time.time() - made > max_age_s:
            return None
        if good and _checked.get(name) != st.st_ino:
            # (read, not through the mapping: a tile's pages come into this process only where a sample reads them)
            with os.fdopen(os.dup(fd), "rb") as fh:
                good = zlib.crc32(fh.read(NBYTES)) == crc
            if good:
                with _lock:
                    if len(_checked) > 8192:
                        _checked.clear()
                    _checked[name] = st.st_ino
    except (OSError, ValueError, struct.error):
        return None
    finally:
        os.close(fd)
    if not good:
        log.debug("shared elevation tile %s: damaged, removed", name)
        _remove(path)
        return None
    if time.time() - st.st_mtime > TOUCH_S:
        try:
            os.utime(path)
        except OSError:
            pass
    return np.frombuffer(m, "<f4", TILE * TILE).reshape(TILE, TILE)


def publish(folder, ident, a, made):
    """Tile a (float32 TILE x TILE, made at time made) in the store, mapped back, or None when it cannot be."""
    if time.monotonic() < _off_until[0]:
        return None
    path = os.path.join(folder, _name(ident))
    body = np.ascontiguousarray(a, "<f4").tobytes()
    if len(body) != NBYTES:
        return None
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        os.makedirs(folder, exist_ok=True)
        _bound(folder)
        with open(tmp, "wb") as f:
            f.write(body)
            f.write(TRAILER.pack(MAGIC, hashlib.sha256(ident.encode()).digest(), made, zlib.crc32(body), NBYTES))
        try:
            os.link(tmp, path)              # (never over a file another process published meanwhile and has mapped)
        except FileExistsError:
            pass
        except OSError:                     # (a file system without links)
            os.replace(tmp, path)
    except OSError as e:
        _off_until[0] = time.monotonic() + RETRY_S
        log.info("shared elevation tiles: not written (%s): private copies for %.0f s", e, RETRY_S)
        return None
    finally:
        _remove(tmp)
    with _lock:
        _written[0] = (_written[0] or 0) + SIZE
    return load(folder, ident, float("inf"))


def _bound(folder):
    """The store cut back when this process wrote enough since its last look; OSError when the disk has no room."""
    with _lock:
        if _written[0] is not None and _written[0] < STORE_MB * 1e6 / 16:
            return
        _written[0] = 0
    prune(folder)
    if shutil.disk_usage(folder).free < MIN_FREE_MB * 1e6:
        with _lock:
            _written[0] = None              # (looked at again at the next try)
        raise OSError("less than %.0f MB free" % MIN_FREE_MB)


def prune(folder):
    """The store cut back to 80 % of STORE_MB when over it, the least recently read first; old temporary files too."""
    files, now = [], time.time()
    try:
        with os.scandir(folder) as it:
            for e in it:
                try:
                    st = e.stat()
                except OSError:
                    continue
                if e.name.endswith(".tmp"):
                    if now - st.st_mtime > TMP_KEEP_S:
                        _remove(e.path)
                elif e.name.endswith(SUFFIX):
                    files.append((os.stat(e.path).st_mtime if os.name == "nt" else st.st_mtime, st.st_size, e.path))
    except OSError:
        return
    total = sum(f[1] for f in files)
    if total <= STORE_MB * 1e6:
        return
    for _t, size, path in sorted(files):
        if total <= 0.8 * STORE_MB * 1e6:
            break
        if _remove(path) or not os.path.exists(path):
            total -= size
