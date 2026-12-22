# Server memory on a car drive: what the limit and the process counts do (2026-12-22)

Measurement only, no code changed: upstream has open PRs on the worker pools and memory gates (see "Upstream changes to watch" in
[the change list](flight-perf-changes.md)).

**In short**
- **A Max RAM of 8 GB doesn't hold: the server peaks at 13.7 GB.** It still starts the desktop set of 11 processes, whose working sets don't fit.
- **6 GB peaks at 8.1 GB**, because it switches to the small layout (5 processes). It uses 55 % less memory than Auto and 22 % less CPU.
  Ground blocks at the start come roughly 15 % later than on Auto; blocks further along the drive come sooner.
- **One road process** (`--road-processes 1`) saves 3.2 GB at the peak and 24 % CPU, but trees come minutes later and fewer road tiles are made in time.

## Method

The game's messages from a cold downtown Chicago car drive (`car17-plw-r1`, 17 m/s) played to the server alone for 300 s, then drained
to idle. Each run on a fresh `base` cache. Test PC as always (i7-7700K, 31 GB), commit `0cc7d1630`, changes 01, 02, 05 and 08 on.
Memory is PSS, summed over the server's processes, sampled through the run.

Two passes: all seven cases once, then Auto, 8 GB, 6 GB and one road process twice more (interleaved).

## Results, 3 runs each

| | Auto (19.2 GB here) | `--max-ram-gb 8` | `--max-ram-gb 6` | `--road-processes 1` |
|---|---|---|---|---|
| PSS max (GB, 1000 MB) | 17.7 / 18.5 / 17.9 | 14.0 / 13.2 / 13.9 | **8.2 / 8.1 / 8.1** | 14.7 / 15.0 / 14.8 |
| PSS mean (GB) | 12.4 / 12.5 / 12.1 | 10.0 / 9.4 / 9.8 | **5.9 / 5.8 / 5.9** | 10.5 / 10.5 / 10.4 |
| server core-s | 1274 / 1223 / 1225 | 1274 / 1282 / 1259 | **1020 / 949 / 922** | 942 / 937 / 942 |
| caches dropped (times) | 3 / 1 / 2 | 28 / 33 / 26 | 15 / 15 / 16 | 0 / 0 / 0 |
| ground block ready, median of 6 (s) | 17 / 76 / 80 | 9 / 78 / 74 | 90 / 90 / 93 | 74 / 75 / 70 |
| the fifth block, asked for while driving (s) | 4.3 / 6.5 / 6.3 | 8.3 / 23.0 / 23.4 | **3.6 / 3.4 / 3.5** | 3.9 / 3.9 / 4.0 |
| first road tile (s) | 117 / 107 / 110 | 113 / 104 / 103 | 101 / 98 / 98 | 105 / 100 / 107 |
| road tiles made | 63 / 66 / 63 | 68 / 59 / 67 | 69 / 65 / 60 | 54 / 54 / 53 |
| trees tile, median (s) | 56 / 23 / 28 | 38 / 33 / 29 | 89 / 15 / 10 | 137 / 135 / 246 |
| far field complete (s) | 161 / 155 / 157 | 271 / 259 / 266 | 184 / 171 / 181 | 135 / 132 / 136 |

Run 1 of Auto and of 8 GB got two early blocks in 5-28 s that every other run got in 70-80 s, hence their low medians. With six blocks a run,
read the block times as rough.

One run each: 12 GB peaked at 15.0 GB (mean 10.6), 4 GB at 7.6 GB (mean 5.5, 934 core-s), one far-tile worker (`--workers 1`) at 17.4 GB
(mean 11.7). The 4 GB run logged one ERROR: a rough block's rebuild was abandoned (`pools.Abandoned`), and the old block stayed.

## Why the limit doesn't hold

`budget.tier` picks the process layout from the limit. 8 GB still counts as desktop, 6 GB as small. The watchdog (`memwatch.py`) can then only
drop caches and replace processes. After a drop a worker still holds 0.5-1.1 GB and the main process ~2 GB, so 11 processes stay
above 8 GB. At 8 GB it dropped caches 26-33 times a run, which costs time too: the far field took 70 % longer than on Auto, and the block
asked for while driving took 23 s in two of three runs. The server logs that "the limit is too low for this place".

So 8 GB costs more than 6 GB in memory, CPU, the far field and driving blocks. The exact switch point between them was not looked for.

## What it means

- **A player short of RAM should set 6 GB, not 8**, on a PC like this one. The setting changes the layout only after a restart.
- **Idea for upstream:** choose the layout by what the processes need (about 13 GB here for the desktop one), not only by the limit.
  A limit under that should start fewer processes.
- `BNGE_TASKS_PER_CHILD` was planned but not run: it only acts on the lean tiers (under ~10 GB of RAM, one road process).
- The main process holds 2-3 GB whatever the limit, and a cache drop only takes it to about 2 GB. What fills it was not looked at. It is
  the largest single process, so it is a good next place to look.

## Not verified

In game (frame times with the small layout), warm drives, other cities, other PCs, a PC that is really short of RAM, longer drives, and
whether the 6 GB world looks the same (its far field had 440 tiles against 487 in the first pass).
