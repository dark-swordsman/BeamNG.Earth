#!/usr/bin/env python3
"""Where the server's CPU goes, from py-spy's raw stacks (py-spy record --subprocesses --format raw).

    stacks.py STACKS.txt [--pids PIDS.txt] [--top 25] [--role ROLE]

PIDS.txt: "pid comm" lines (the pools name their processes bnge:<pool>); without it processes are named by pid.
Prints, per role (pool): its share of all samples, then the functions with the most self samples (where the CPU is
spent, a native kernel's time counted in the Python function that called it) and the most inclusive samples (the
server's own functions only: the stages).
"""
import argparse
import collections
import os
import re

SERVER_MODULES = {f for f in os.listdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "server"))
                  if f.endswith(".py")}

FRAME = re.compile(r"^(?P<fn>.*?) \((?P<file>[^()]*?)(?::(?P<line>\d+))?\)$")


def short(frame):
    m = FRAME.match(frame)
    if not m:
        return frame
    f = m.group("file")
    for root in ("/server/", "/tools/", "site-packages/", "/lib/python3"):
        i = f.find(root)
        if i >= 0:
            f = f[i + 1:] if root.startswith("/") else f[i:]
            break
    return f"{m.group('fn')} ({f})"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stacks")
    ap.add_argument("--pids")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--role")
    a = ap.parse_args()
    names = {}
    if a.pids:
        for ln in open(a.pids):
            p = ln.split()
            if len(p) >= 2:
                names[p[0]] = p[1]
    total = 0
    by_role = collections.Counter()
    self_c = collections.defaultdict(collections.Counter)
    incl_c = collections.defaultdict(collections.Counter)
    for ln in open(a.stacks, errors="replace"):
        ln = ln.rstrip("\n")
        if not ln:
            continue
        stack, _, n = ln.rpartition(" ")
        try:
            n = int(n)
        except ValueError:
            continue
        frames = stack.split(";")
        role = "?"
        procs = []
        while frames and frames[0].startswith("process "):
            procs.append(frames.pop(0))
        if procs:       # (--subprocesses: the parents' process frames first, the sampled process last)
            last = procs[-1]
            pid = last.split()[1].split(":")[0]
            role = names.get(pid, "earthd" if len(procs) == 1 and "earthd.py" in last else f"pid {pid}")
        frames = [f for f in frames if not f.startswith("thread ")]
        if not frames:
            continue
        total += n
        by_role[role] += n
        self_c[role][short(frames[-1])] += n
        seen = set()
        for f in frames:
            s = short(f)
            m = FRAME.match(f)
            base = os.path.basename(m.group("file")) if m else ""
            if base in SERVER_MODULES and s not in seen:
                seen.add(s)
                incl_c[role][s] += n
    print(f"{total} samples")
    for role, n in by_role.most_common():
        if a.role and role != a.role:
            continue
        print(f"\n== {role}: {n} samples, {100.0 * n / total:.1f} % of all")
        print("  self (where the CPU is spent):")
        for fn, c in self_c[role].most_common(a.top):
            print(f"    {100.0 * c / n:5.1f} %  {fn}")
        print("  inclusive (server functions: the stages):")
        for fn, c in incl_c[role].most_common(a.top):
            print(f"    {100.0 * c / n:5.1f} %  {fn}")


if __name__ == "__main__":
    main()
