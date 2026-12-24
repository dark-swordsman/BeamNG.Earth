"""BNGE_KEY_WHY=1 (diagnostic, off): why a graded terrain block or a map cell's road plans had to be made again.

Per place (a block: its anchor, centre, size and height quantum; plans: their map cell) <cache>/keywhy/<kind>/ holds the
parts of the key its last build had, and those of the last one kept. A miss logs one line at INFO:

    keywhy block 0,-128: MISS changed: tags.block; versions.lanes ('a' -> 'b')
    keywhy plan 14/4203/6088: MISS same key, last build not kept: something it read failed or was missing
    keywhy block 0,-128: HIT

"first time" is a place with no note: never built with this diagnostic on (or under another anchor). Nothing is keyed by,
or built from, these notes. Environment values are kept as hashes only."""
import hashlib
import json
import logging
import os
import threading

log = logging.getLogger("earthd.keywhy")

ON = os.environ.get("BNGE_KEY_WHY", "").strip().lower() in ("1", "on", "true", "yes")
SHOW = 48                   # characters of a part's value shown; a longer one is its hash


def _short(v):
    r = repr(v)
    return r if len(r) <= SHOW else "#" + hashlib.sha256(r.encode()).hexdigest()[:10]


def _hash(v):
    return "#" + hashlib.sha256(repr(v).encode()).hexdigest()[:10]


def flat(parts, prefix=""):
    """parts (nested dicts) as one {dotted name: short text}."""
    out = {}
    for k, v in parts.items():
        if isinstance(v, dict):
            out.update(flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = _short(v)
    return out


def env_parts(env):
    """blockcache.env_key()'s names, their values hashed; the session's builds (KEY_STABLE) by dataset."""
    out = {}
    for k, v in env:
        if k == "pages" and isinstance(v, tuple):
            out.update({f"pages.{ident.split('|', 1)[0]}": d for ident, d in v})
        else:
            out[k] = _hash(v)
    return out


def _path(cache_dir, kind, place):
    return os.path.join(cache_dir, "keywhy", kind, hashlib.sha256(repr(place).encode()).hexdigest()[:24] + ".json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def reason(note, key, parts):
    """The words after "MISS" for a build keyed (key, parts: flat) at a place whose note is note ({} none)."""
    kept, last = note.get("kept"), note.get("last")
    if not last:
        return "first time"
    if kept and kept["key"] == key:
        return "same key, kept before: its files are gone or unreadable"
    if not kept or last["key"] == key:
        return f"{'same key' if last['key'] == key else 'never kept here'}, last build not kept: {last.get('why') or '?'}"
    old = kept["parts"]
    names = sorted(n for n in set(old) | set(parts) if old.get(n) != parts.get(n))
    if not names:
        return "another key of the same parts (a part this diagnostic does not list)"
    return "changed: " + "; ".join(f"{n} ({old.get(n, 'none')} -> {parts.get(n, 'none')})" for n in names[:12]) \
        + (f"; and {len(names) - 12} more" if len(names) > 12 else "")


def miss(cache_dir, kind, label, place, key, parts):
    try:
        log.info("keywhy %s %s: MISS %s", kind, label, reason(_read(_path(cache_dir, kind, place)), key, flat(parts)))
    except Exception as e:          # (a diagnostic never fails a build)
        log.info("keywhy %s %s: %s: %s", kind, label, type(e).__name__, e)


def hit(kind, label):
    log.info("keywhy %s %s: HIT", kind, label)


def built(cache_dir, kind, place, key, parts, kept, why=None):
    """A build's end: its key and parts in the place's note; kept: whether it was kept, why (not)."""
    try:
        path = _path(cache_dir, kind, place)
        note = _read(path)
        rec = {"key": key, "parts": flat(parts)}
        if kept:
            note["kept"] = rec
        note["last"] = dict(rec, why=why)
        if not os.path.isdir(cache_dir):
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(note, fh)
        os.replace(tmp, path)
    except Exception as e:
        log.info("keywhy %s: note: %s: %s", kind, type(e).__name__, e)
