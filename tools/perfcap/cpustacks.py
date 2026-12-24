#!/usr/bin/env python3
"""Where the server's CPU went, from BNGE_SAMPLE=cpu:<folder>/s (server/sampler.py): CPU seconds, not samples.

    cpustacks.py FOLDER [--role far] [--under FUNC] [--top 30] [--lines] [--tree DEPTH] [--rss]

Per role (the processes' names): the functions by their own CPU and by CPU anywhere below them. --under: only stacks
with FUNC (a part of "file.py:name"), counted from there down. --lines: own CPU by line. --tree: the calls below.
--rss: each process's last steps up in memory, with what ran then.
"""
import argparse
import collections
import glob
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--role")
    ap.add_argument("--under")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--lines", action="store_true")
    ap.add_argument("--tree", type=int, default=0)
    ap.add_argument("--rss", action="store_true")
    a = ap.parse_args()
    roles = collections.defaultdict(lambda: [0, 0.0, collections.Counter()])
    for p in sorted(glob.glob(os.path.join(a.folder, "*"))):
        if p.endswith((".tmp", ".jobs")):
            continue
        rows = open(p, errors="replace").read().splitlines()
        head = [r[1:].split(" ", 1) for r in rows if r.startswith("#")]
        comm = dict(h for h in head if h[0] != "rss").get("comm", "?").replace("bnge:", "")
        r = roles[comm]
        r[0] += 1
        r[1] += float(dict(h for h in head if h[0] != "rss")["process"])
        for row in rows:
            if not row.startswith("#"):
                ms, _, st = row.partition("\t")
                r[2][st] += float(ms) / 1000
        if a.rss and (not a.role or a.role in comm):
            print(f"== {comm} {os.path.basename(p)}")
            for k, v in head:
                if k == "rss":
                    mb, _, st = v.partition(" ")
                    print(f"  {mb} MiB: " + " || ".join(";".join(x.split(";")[-9:]) for x in st.split(" || ")))
    if a.rss:
        return
    for comm, (n, cpu, stacks) in sorted(roles.items(), key=lambda kv: -kv[1][1]):
        if a.role and a.role not in comm:
            continue
        own, below, tree = collections.Counter(), collections.Counter(), collections.Counter()
        total = 0.0
        for st, s in stacks.items():
            fr = st.split(";")
            if a.under:
                i = next((i for i, f in enumerate(fr) if a.under in f), None)
                if i is None:
                    continue
                fr = fr[i:]
            total += s
            name = [f.rsplit(":", 1)[0] if f.count(":") >= 2 else f for f in fr]
            own[fr[-1] if a.lines else name[-1]] += s
            for f in set(name):
                below[f] += s
            if a.tree:
                for d in range(1, min(a.tree, len(name)) + 1):
                    tree[tuple(name[:d])] += s
        print(f"\n## {comm}: {n} processes, {cpu:.1f} CPU-s" + (f", {total:.1f} under {a.under}" if a.under else ""))
        if a.tree:
            def show(at, d):
                for k, s in sorted(((k, s) for k, s in tree.items() if len(k) == d + 1 and k[:d] == at),
                                   key=lambda x: -x[1]):
                    if s >= total * 0.01:
                        print(f"  {s:7.1f} {'  ' * d}{k[-1]}")
                        show(k, d + 1)
            show((), 0)
            continue
        for title, c in (("own", own), ("with what it calls", below)):
            print(f"  {title}:")
            for f, s in c.most_common(a.top):
                print(f"  {s:7.1f}  {100 * s / max(total, 1e-9):4.1f} %  {f}")


if __name__ == "__main__":
    main()
