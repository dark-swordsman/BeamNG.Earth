#!/usr/bin/env python3
"""What the server's memory is made of, from a BNGE_MEMPROBE run (server/memprobe.py; debug, fork).

    memprobe_report.py PROBE_DIR [--ask N] [--owners N]

One table a snapshot: each process's anonymous memory (RAM + swap) split into Python's small objects, arrays, bytes,
other native memory in use, freed memory still held, thread stacks and the rest; then the owners by pool, the data held
by several processes at once (arrays by content, pages by content), and the jobs' peaks. MB = 2^20 bytes."""
import argparse
import collections
import glob
import json
import os
import statistics


def load(d):
    recs = []
    for p in sorted(glob.glob(os.path.join(d, "*.jsonl"))):
        with open(p) as f:
            recs += [json.loads(line) for line in f if line.strip()]
    return recs


def split(r):
    """One process's anonymous memory by kind (MB)."""
    m, s = r["maps"], r["status"]
    held = lambda c: sum(v["anon"] + v["swap"] for k, v in m.items() if c(k))
    total = s["RssAnon"] + s["VmSwap"]
    glibc = held(lambda k: k == "[heap]" or k.startswith("[anon: glibc: malloc"))
    stacks = held(lambda k: "pthread stack" in k or k == "[stack]")
    libs = held(lambda k: k.startswith("file:"))
    own = r.get("owners") or []
    arr = sum(o["arrays"] for o in own)
    byt = sum(o["bytes"] for o in own)
    obj = sum(o["objects"] for o in own)
    py = r["py"].get("arenas", 0)
    in_use = r["malloc"]["in_use"] + r["malloc"]["mmapped"]
    big_obj = max(0.0, obj - r["py"].get("live", 0))        # (objects over 512 bytes are malloc's)
    return dict(total=total, py_small=r["py"].get("live", 0), py_free=py - r["py"].get("live", 0), arrays=arr,
                bytes=byt, py_big=big_obj, native=in_use - arr - byt - big_obj, freed=r["trimmed"],
                glibc=glibc, frag=glibc - in_use - r["trimmed"], stacks=stacks, libs=libs,
                rest=total - glibc - py - stacks - libs, file=s["RssFile"], shm=s["RssShmem"])


COLS = ("total", "py_small", "py_free", "arrays", "bytes", "py_big", "native", "freed", "frag", "stacks", "libs",
        "rest", "file")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--ask")
    ap.add_argument("--owners", type=int, default=14)
    a = ap.parse_args()
    recs = load(a.dir)
    for r in recs:
        if r["ev"] == "error":
            print("ERROR", r["pid"], r["pool"], r["e"])
    st = collections.defaultdict(list)
    for r in recs:
        if r["ev"] == "stage":
            st[(r["what"], r["pool"])].append(r["RssAnon"] + r["VmSwap"])
    print("start of a worker, private anonymous MB (median):",
          {f"{k[1]} {k[0]}": round(statistics.median(v)) for k, v in sorted(st.items())})
    asks = [a.ask] if a.ask else list(dict.fromkeys(r["ask"] for r in recs if r["ev"] == "deep"))
    for ask in asks:
        deep = sorted((r for r in recs if r["ev"] == "deep" and r["ask"] == ask), key=lambda r: (r["pool"], r["pid"]))
        only0 = {r["pid"] for r in recs if r["ev"] == "deep0" and r["ask"] == ask} - {r["pid"] for r in deep}
        print(f"\n===== snapshot {ask}: {len(deep)} processes" + (f", {len(only0)} without owners {only0}" if only0 else ""))
        print(f"{'pool':14}{'pid':>8}" + "".join(f"{c:>9}" for c in COLS))
        tot = collections.Counter()
        for r in deep:
            s = split(r)
            tot.update({c: s[c] for c in COLS})
            print(f"{r['pool']:14}{r['pid']:>8}" + "".join(f"{s[c]:>9.0f}" for c in COLS))
        print(f"{'ALL':22}" + "".join(f"{tot[c]:>9.0f}" for c in COLS))
        bypool = collections.defaultdict(lambda: collections.defaultdict(list))
        types = collections.defaultdict(collections.Counter)
        for r in deep:
            for o in r.get("owners") or []:
                k = (r["pool"], o["root"])
                bypool[r["pool"]][o["root"]].append(o["arrays"] + o["bytes"] + o["objects"])
                types[k].update(o["types"])
        for pool, own in bypool.items():
            n = sum(1 for r in deep if r["pool"] == pool)
            print(f"\n-- {pool} ({n} processes): owners, MB each process")
            for k, v in sorted(own.items(), key=lambda kv: -sum(kv[1]))[:a.owners]:
                t = ", ".join(f"{x} {y / n:.0f}" for x, y in types[(pool, k)].most_common(4))
                print(f"  {sum(v) / n:7.0f}  {k:48} {[round(x) for x in v]}  ({t})")
        for r in deep:
            for f in r.get("caches") or []:
                if f.get("n") or len(f) > 2:
                    print("  cache", r["pool"], r["pid"], {k: v for k, v in f.items()})
            print("  largest cells", r["pool"], r["pid"], list((r.get("cells") or {}).items())[:6])
        views = collections.Counter()
        for r in deep:
            for o in r.get("owners") or []:
                views.update(o.get("views") or {})
        print("buffers' contents by array type:", {k: round(v) for k, v in views.most_common(12)})
        # the same arrays in several processes
        seen = collections.defaultdict(list)
        for r in deep:
            for h, (mb, root, dt, shape) in (r.get("big") or {}).items():
                seen[h].append((r["pid"], mb, root))
        dup, allmb, inside = collections.Counter(), 0.0, 0.0
        for h, v in seen.items():
            allmb += sum(x[1] for x in v)
            one = min(x[1] for x in v)
            dup[v[0][2]] += sum(x[1] for x in v) - one
        print(f"\narrays and bytes from 64 KB: {allmb:.0f} MB held, {sum(dup.values()):.0f} MB of it copies of data another "
              "process (or the same one) holds; by owner:", {k: round(v) for k, v in dup.most_common(10) if v > 4})
        # the same pages
        cnt, n = collections.Counter(), 0
        for r in deep:
            try:
                with open(os.path.join(a.dir, f"{r['pid']}.{ask}.pages"), "rb") as f:
                    b = f.read()
            except OSError:
                continue
            cnt.update(memoryview(b).cast("Q"))
            n += len(b) // 8
        zero = sum(r["pages"][1] for r in deep)
        print(f"pages: {n * 4 / 1024:.0f} MB not zero, {(n - len(cnt)) * 4 / 1024:.0f} MB of it the same as another page; "
              f"all-zero pages {zero * 4 / 1024:.0f} MB")
    for r in recs:
        if r["ev"] == "holders" and (not a.ask or r["ask"] == a.ask):
            print(f"\nmap layers not in the cache, {r['pool']} {r['pid']} at {r['ask']}: {r['n']}; held by (MB of columns; only by this)")
            for h in r["holders"][:12]:
                print(f"  {h['mb']:7.1f} {h['only']:7.1f}  n {h['n']:3}  {h['path']}")
    jobs = collections.defaultdict(list)
    for r in recs:
        if r["ev"] == "job":
            jobs[(r["pool"], r["fn"])].append(r)
    print("\njobs: spike = high water - before; kept = after - before (MB, resident)")
    for k, v in sorted(jobs.items(), key=lambda kv: -max(x["hwm"] - x["before"] for x in kv[1])):
        sp = sorted(x["hwm"] - x["before"] for x in v)
        big = max(v, key=lambda x: x["hwm"] - x["before"])
        print(f"  {k[0]:13}{k[1]:26} n {len(v):4}  spike med {sp[len(sp) // 2]:6.0f} max {sp[-1]:6.0f}  hwm max "
              f"{max(x['hwm'] for x in v):6.0f}  kept sum {sum(x['after'] - x['before'] for x in v):6.0f}  "
              f"{'; '.join(big['peakAt'][:5])}")


if __name__ == "__main__":
    main()
