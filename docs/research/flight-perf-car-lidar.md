# Car start in downtown Chicago: why the lidar rule lasts 20 minutes (2026-12-21)

Follow-up of [flight-perf-car-roadstall.md](flight-perf-car-roadstall.md), which found that a cold car start in downtown
Chicago (profile `chicago_car17`, recording `car17-r1`) stalls ~20 min because roads are planned on the *lidar rule*
and nothing made on the rule is kept. That write-up guessed that 3-4 lidar cells whose reads fail (retried at 60, 120,
240 s ...) keep the rule in place. Method, machine and route as in [flight-perf-car-baseline.md](flight-perf-car-baseline.md)
(the living room test PC, i7-7700K 4C/8T, replays of `car17-r1` in drain mode). Change list:
[flight-perf-changes.md](flight-perf-changes.md).

## Summary

(filled in below as the runs come)

## 1. The failing lidar reads are not Chicago's

Diagnostic run `dl-car1` (cold car17 drain, commit `11fee6be5`, not a timing run) with two fork diagnostics, both off
by default: `BNGE_LIDAR_PF_LOG=1` (one info line per lidar prefetch read: cell, ok or failed, why, seconds, requests,
MB, faults) and `BNGE_DEBUG_LOGGERS=earthd.roadz,earthd.net,earthd.lidarz` (those loggers at debug level without
`--verbose`).

- **Every downtown Chicago cell's lidar was read without error, within seconds.** The server's prefetch (its own
  process, nearest the player first) read the four downtown cells (14/4203-4204/6089-6090: 209-358 requests, 46-74 MB
  each) 8-12 s after the start, and every Chicago cell it was asked for ok, the last ones about 2 min in.
- **The reads that "fail" are at the spawn place, not in Chicago.** The recording starts at the game's spawn place
  (the `base` cache's place, in Arizona: cells 14/3083-3084/6570-6571) before the teleport to Chicago. Two of those
  cells fail on every try with *short fit* (no network error: the measurement itself read the lidar rule twice, so it
  is not kept), and are retried with the back-off for the rest of the run. That is the "3-4 failed cells" in the
  prefetch summary lines. They cost a few MB per try; they do not hold Chicago up.
- No HTTP errors, timeouts, size limits or rate limits on the lidar host (`s3-us-west-2.amazonaws.com`) in the run.

## 2. What keeps Chicago on the rule: the run's lidar decision is made once, before the prefetch has the cell

How it works (`roadz.RoadZ.gap_answers`, `server/roadz.py`): a road plan needs the lidar answers of every cell holding
a deck end of its roads' candidates, not only its own cell. In a server run a planning process takes a cell's lidar
only if it is on disk already (`PREFETCHED_WAIT_S`, `BNGE_LIDAR_PREFETCH_WAIT`, default 0 s). If not, it asks the
prefetch for it and **decides the rule for that cell for the whole run**, the same in every process (a decision file
in the run's `gapsession` folder). Nothing built on a rule cell is kept; the late pool plans it again later in its own
decision run ([latework.py](../../server/latework.py)).

`dl-car1`: 53 Chicago cells were decided. 13 (the downtown core) had their lidar on disk and got real answers; **40 were
decided on the rule, and the prefetch read every one of them 2 to 22 s after that decision** (e.g. 14/4201/6090
decided at +52 s, read at +65 s; 14/4205/6093 decided +52 s, read +59 s). The rule then stood for those 40 cells for
the rest of the run (~25 min), so every downtown plan that reads one of them is made on the rule and not kept, and is
made again and again (the herd of [flight-perf-car-roadstall.md](flight-perf-car-roadstall.md) B).

The same in every earlier cold run (their caches keep the decision folders):

| Run | Chicago cells decided | on the rule | late pool's own decisions (rule) |
|---|---|---|---|
| c-car-base1 (cold) | 53 | 40 | 53 (0) |
| c-car-base2 (cold) | 53 | 40 | 53 (0) |
| c-car-base3 (cold) | 53 | 40 | 53 (0) |
| bc-car1 (builds-cold) | 53 | 40 | 53 (0) |
| dl-car1 (cold, diagnostic) | 53 | 40 | |
| warm runs (w-car-base2, 3) | 30 | 0 | |

**Why the late pool doesn't rescue it sooner**: the late pool would plan those cells with the lidar in (in the end it
did: 65, 1.1, 20 and 3.7 s for the four downtown cells in c-car-base1), but it runs only when the server has room
(`Server.late_idle`: no anchor's first block building, the road processes not all busy). The first block is held up by
the very plans the late pool would fix, so it waits until the foreground is done, ~25 min in.
