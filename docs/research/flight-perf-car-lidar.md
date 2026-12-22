# Car start in downtown Chicago: why the lidar rule lasts 20 minutes (2026-12-21)

Follow-up of [flight-perf-car-roadstall.md](flight-perf-car-roadstall.md), which found that a cold car start in downtown
Chicago (profile `chicago_car17`, recording `car17-r1`) stalls ~20 min because roads are planned on the *lidar rule*
and nothing made on the rule is kept. That write-up guessed that 3-4 lidar cells whose reads fail (retried at 60, 120,
240 s ...) keep the rule in place. Method, machine and route as in [flight-perf-car-baseline.md](flight-perf-car-baseline.md)
(the living room test PC, i7-7700K 4C/8T, replays of `car17-r1` in drain mode). Change list:
[flight-perf-changes.md](flight-perf-changes.md).

## Summary

- **The failing lidar reads were a red herring.** Every downtown Chicago cell's lidar was read without an error within
  seconds. The 2-4 "failed" cells in the prefetch summaries are at the recording's spawn place in Arizona, before the
  teleport (short fits, no network error). No HTTP errors, timeouts, size or rate limits on the lidar host.
- **What holds Chicago on the rule is the server's own decision policy.** When a road plan needs a cell's lidar answers
  and the file is not on disk yet, the planning process decides "rule" for that cell **for the whole run** at once
  (upstream's `PREFETCHED_WAIT_S`, env `BNGE_LIDAR_PREFETCH_WAIT`, default 0 s). In every cold car17 run 40 of the 53
  Chicago cells were decided that way, and the prefetch had each of them on disk 2-22 s later. Nothing planned on them is
  kept, and the late pool that would plan them properly only runs once the foreground is idle, ~25 min in.
- **Upstream's own switch `BNGE_LIDAR_PREFETCH_WAIT=30` removes the stall** (cold car17 drain, 3 runs each side):
  server work 9,482 -> 762 core-s (-92 %), drain after the cut 1,528 -> 91 s, terrain ready (median) ~1,199 -> ~50 s,
  first road tiles in 62-93 s (none in 20 min before), plan waits worst 240 -> 71-75 s, no worker restarts, no rule
  decisions left. That is about what a fully warm cache costs (613 core-s, ready 57 s).
- **Same output as the late pool's:** the plans made with the wait are byte-identical to the complete plans the late
  pool kept in the base run, in all 14 Chicago cells compared (2 runs).
- **`BNGE_LIDARZ=on` (upstream's lidar answer CDN) does nothing today:** the CDN has no product for this server
  version (manifest 404, "none built for version ..."), so the run was the same as cold (1 run).
- The flight drains show the same pattern (chi-low50: 56 of 58 cells on the rule; Phoenix: 65 of 76), from their caches.
- **Downsides** (sections 6-7): with 10 s instead of 30 s the stall came back on a slowed connection (1 run each); the
  wait delays the first rough block (fast line +2-20 s, slowed line ~+45 s, single runs) and, in Midtown Manhattan where
  base has no stall, the first usable terrain by ~27 s, while roads and graded blocks come ~19 s sooner and server work
  drops 32 % (3 runs each).
- **Game** (section 8, 1 run): with the wait the car drove 2.19 km in 270 s through the Loop (base: 0.51 km in 20 min),
  33 road tiles; it was still held at times and the run ended at a bridge tile not yet loaded.
- **`BNGE_LATE_EARLY=1`** (fork experiment) does not remove the stall (1 run, stopped at ~7 min). Recommendation at the
  end: a non-zero default, ideally a smarter wait.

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

## 3. The fix: let the first planner wait for the cell (upstream's existing switch)

`BNGE_LIDAR_PREFETCH_WAIT` (`roadz.PREFETCHED_WAIT_S`) is upstream's own switch, default 0. No code change.

**What the wait does.** In `gap_answers`, when a planning thread asks for cells that are neither decided for the run nor
on disk, it starts one reader thread per cell (`build`: `RoadZ.lines`, which reads the 3DEP points in that process,
sharing node reads with the prefetch through the part claims) and joins them for at most the wait, all cells of the
call in parallel. A cell read in time gets its real answers as the run's decision; one not read in time gets the rule
for the run as today, and its read in that process is stopped (`_dropped`). So the wait blocks **the calling planning
thread** (a block, road tile or far tile process's plan thread), **once per gap_answers call that meets undecided cells,
at most the wait each time**, and each cell is decided only once per run (the decision file); other processes that ask
while it is undecided may wait at the same time. It does not touch the game or the server's main loop.

**Why the default is 0** (upstream commit `51cef7f07`, 2026-11-13, "Lidar off planning's critical path"): before it,
planning waited `LIDAR_GAPS_WAIT_S` (8 s; 1 s after a first miss) and read the points inside planning; a cold Manhattan
visit read 541 MB of EPT nodes from inside planning before its graded first block and still left 53 of 95 cells on the
rule; a cold Denver road tile spent 43 of 132 s in these waits on a slow connection. The commit moved the reads to a
prefetch in the server's own process, made planning take the rule at once, and added the late pool to rebuild what was
planned on the rule. The design assumed the late pool catches up; in a dense downtown start it doesn't, because it
waits for the foreground to go idle and the foreground is busy re-planning on the rule.

**Runs** (living room test PC, cold car17 drain: 120 s of `car17-r1`, then until idle, max 2400 s; commit `2e3c89140`;
baseline `c-car-base1..3` at `35cd5b850`: the code differs only by fork switches that default off and diagnostics, same
machine, method and environment otherwise):

| | base mean (3) | c-car-pw1 | c-car-pw2 | c-car-pw3 | wait mean (3) | warm base mean (3) |
|---|---|---|---|---|---|---|
| server core-s | 9,482 | 781 | 755 | 750 | **762 (-92 %)** | 613 |
| drain after the cut (s) | 1,528 | 114 | 84 | 75 | **91** | 46 |
| terrain ready median (s) | 1,199 | 52 | 50 | 48 | **50** | 57 |
| provisional block median (s) | 603 | 23 | 21 | 20 | 21 | |
| road tile median (s) | none in 20 min | 63 | 93 | 91 | 82 | 66 |
| block / far tile / road tile / main core-s | 3,205 / 2,939 / 1,968 / 1,253 | 267 / 180 / 117 / 182 | 295 / 175 / 88 / 164 | 295 / 171 / 87 / 164 | 286 / 175 / 97 / 170 | 254 / 162 / 96 / - |
| server PSS mean / max (MB) | 13,068 / 16,032 | 9,788 / 16,229 | 9,919 / 16,941 | 9,538 / 16,924 | 9,748 / 16,698 | 7,991 / 14,837 |
| plans waited (worst s) | 42-50 (240) | 16 (71) | 17 (73) | 17 (75) | | 11-12 (54) |
| "made here after all" / workers restarted | 24 / 4-6 | 0 / 0 | 0 / 0 | 0 / 0 | | |
| Chicago cells on the rule | 40 of 53 | 0 of 53 | 0 of 53 | 0 of 53 | | 0 of 30 |
| lidar read (prefetch summary) | 294 MB | 280 MB | 253 MB | 259 MB | | |

**Result: helped**, far beyond run-to-run noise on every number it targets; peak memory unchanged within noise (mean PSS
lower, because the herd is gone). Road tiles in pw2/pw3 queue a little longer than warm (median 91-93 s vs 66 s).

## 4. Does the wait change the output?

It changes which plans are made on the rule, not what a complete plan is. The run-local plan files (`plans/<run>/r10/.../
<cell>.npz`) compared by hash, Chicago cells:

- `c-car-pw1` and `c-car-pw2` (wait): all complete (no `.short` marker), **byte-identical to each other and to the late
  pool's complete plans of `c-car-base1`** (its `-late` run, own decision run with the lidar in) in all 14 cells both
  have. That late-pool copy is what the base run keeps and what a warm run then reads.
- `c-car-base1` foreground: all 23 plans short (made on the rule, never kept); 6 of the 14 differ from the complete ones.
- `bcl-car1` (the cache surgery run, lidar answers kept): its complete plans differ from the late pool's / the wait's in
  4 downtown cells (arrays `c`, `z` and the meta's `plans`). Not explained; that run started from a hand-edited cache, so
  I take the late pool's copy as the reference.

So with the wait, the first plans are the kept, warm-equivalent ones instead of rule plans that are thrown away.

## 5. `BNGE_LIDARZ=on`: upstream's lidar answer CDN

One cold car17 drain (`c-car-lz1`, `BNGE_LIDARZ=on`, lidarz logger at debug): 9,718 core-s, drain 1,577 s, terrain ready
1,239 s, 49 plan waits (worst 240 s), 4 restarts: the same as the cold base. The server asked the project's existing CDN
host (`tiles.tgforever.net`, path `/lz/lz2/<lkey>/manifest.bnlm`) for the manifest of its lidarz version key; the answer
was a 404 ("lidarz: none built for version fc7ba291f260bdd92ce3f747271c5a6e"), so it downloaded nothing more and read the
lidar as usual. The product is off by default (the CDN switch file doesn't enable it) and, for this server version, not
built. It would only help where upstream builds it.

## 6. Downside check: a shorter wait, and slow or absent lidar

**A 10 s wait** (`c-car-pwten1`, one run, commit `4c2ab7663`): 761 core-s, drain 77 s, 0 of 54 Chicago cells on the
rule: the same as 30 s on this connection. The planning process starts reading the cell itself during the wait
(sharing node reads with the prefetch), so the reads land sooner than the prefetch alone had them (2-22 s after the
decision in the base runs).

**Where the wait can't cost anything**: it applies only to cells with a deferred lidar source (`roadz.sources_at`: the US
3DEP box, Hong Kong, German states with `dedom` shards) that hold a deck end of a road's candidates. Elsewhere there is no
decision and no wait. Inside the US, a cell with no bridges or no 3DEP dataset answers at once from the map
(`lidar_inputs` returns no datasets: no network).

**A slow connection** (one run each, commit `4c2ab7663`; `BNGE_NET_MBPS=0.25`, the server's own test throttle: every
response of this server takes at least its size at 0.25 MB/s per connection slot, so the lidar host's 16 slots give at
most ~4 MB/s; it slows every download, not only the lidar, and only this server; no system-wide network change):

| slow connection, cold car17 | base (`c-car-slow-base`) | wait 10 s (`c-car-slow-w10`) | wait 30 s (`c-car-slow-w30`) |
|---|---|---|---|
| Chicago cells on the rule | 27 of 35 decided when stopped | 11 of 46 | **0 of 54** |
| server core-s | (stopped at ~5 min, stalling as cold base) | 9,713 | **490** |
| drain after the cut (s) | (stopped) | 1,627 (the full stall) | **164** |
| first Chicago provisional block, build time in the worker (s) | 34.6 | 70.8 | 78.8 |
| plans waited (worst s) / workers restarted | | 48 (240) / 3 | 9 (84) / 0 |

(The slow base run was stopped after ~5 min to save its ~28 min: it had already decided 27 Chicago cells on the rule,
the stall's signature. Neither slow run logged a `terrain_ready` line for Chicago, so the provisional block and the drain
are the comparable numbers. The slow wait-30 run's 490 core-s is below the fast runs' ~760; the throttle cuts other
downloads' work too; not looked into.)

- **10 s is not enough on a slower line**: 11 cells still went to the rule and the whole stall came back.
- **30 s held** on this throttle: no rule cells, drained in 164 s.
- **The cost**: the wait sits on the first block's critical path. The first Chicago provisional block took 15-15.5 s
  to build in the base runs and 17-36 s with the wait (3 fast runs: 35.8 / 18.2 / 17.0 s; 16.6 s with 10 s); on the slow
  line 34.6 s base vs 78.8 s with 30 s (one run each). So the first rough block comes up to ~20 s later on a fast line and
  ~45 s later on this slow one, against a graded world ~20 min sooner.
- **Worst case by construction**: each `gap_answers` call that meets undecided cells blocks its planning thread for at
  most the wait; a thread whose plan needs several calls in turn can wait that long more than once (not seen as a problem
  here: plan waits fell). When a cell's lidar can't arrive in time at all (blackholed host: requests time out after 30 s;
  very slow line), every first ask of a cell pays the full wait and then takes the rule anyway, so the start is later by
  up to the wait per call and the stall stays. A refused or failing host fails fast and costs little. Not measured: a
  blackholed lidar host (no safe per-server way to do it without changing the code or the system's network).

## 7. A second dense US city: Midtown Manhattan

New profile `tools/perfcap/profiles/manhattan_car17.json` (5th Ave & 34th St -> 59th St -> Columbus Circle -> 8th Ave ->
34th St, twice, 17 m/s, ~10 km) and recording `man17-r1`: one cold game run with base code at `f130642b4`, starting at
the same spawn place as `car17-r1` (the mod's last-position file set to it first; the first try started in Chicago,
where the previous game run had left the car, and was thrown away).

**In the game the car was not held in Manhattan**: it drove the whole route (~15 min), terrain ready median 16.6 s, road
tiles median 25 s, no edge-guard hold, 76 fps after the start, p99 28 ms, 8.5 frames over 50 ms a minute (one game run).
The rule decisions happen there too (70 of 72 cells in the recording), but Manhattan's plans on the rule are cheap
compared with Chicago's rail-heavy Loop, so no herd builds up.

Replays of `man17-r1` (cold drain, 120 s cut, interleaved, 3 runs each side, commit `f130642b4`):

| | base 1 / 2 / 3 | base mean | wait 30 s 1 / 2 / 3 | wait mean | change |
|---|---|---|---|---|---|
| server core-s | 1,226 / 1,168 / 1,192 | 1,195 | 819 / 800 / 804 | 808 | **-32 %** |
| drain after the cut (s) | 222 / 178 / 224 | 208 | 78 / 76 / 76 | 77 | **-63 %** |
| first usable terrain, `terrain_ready` median (s) | 44.5 / 44.5 / 45.8 | 44.9 | 72.7 / 71.7 / 70.7 | 71.7 | **+27 s (worse)** |
| graded terrain blocks, `terrain_s` median (s) | 99.5 / 96.5 / 98.1 | 98.0 | 79.6 / 79.0 / 77.9 | 78.8 | -19 s |
| road tiles median (s) | 108.6 / 104.2 / 107.8 | 106.9 | 87.7 / 88.5 / 87.0 | 87.7 | -19 s |
| provisional blocks median (s) | 39.3 / 40.2 / 42.0 | 40.5 | 43.3 / 42.3 / 41.3 | 42.3 | +2 s |
| block / far tile / road tile / main core-s | 438 / 210 / 163 / 306 | | 279 / 181 / 83 / 231 | | |
| server PSS mean / max (MB) | 12,005 / 17,449 | | 10,370 / 17,220 | | |
| plans waited (worst s) | 10-11 (85-120) | | 6-7 (58-62) | | |
| Manhattan rule decisions (main run) | 63 | | 0 | | |

**Result in Manhattan: mixed.** A third less server work, graded blocks and road tiles ~19 s sooner, but the first usable
terrain ~27 s later: the first planners now wait for the lidar instead of answering at once on the rule. A car player
starting there sees the ground come in later and the finished roads sooner.

## 8. A real game run on car17 with the wait

`car17-pw-r1`: one cold game run, `BNGE_LIDAR_PREFETCH_WAIT=30`, commit `f130642b4`, same start as `car17-r1` (spawn
place, then the teleport to State & Roosevelt), same profile, recorded too.

| | car17-r1 (base, 2026-12-21) | car17-pw-r1 (wait 30 s) |
|---|---|---|
| distance driven | 0.51 km in 1,200 s | **2.19 km in 270 s** (then the run ended, below) |
| edge guard (1 s samples) | hold 1,164, clear 29, warn 7 | hold 118, clear 117, warn 23, off 12 |
| road tiles delivered | none in 20 min | 33, median 17.3 s (p95 119 s) |
| terrain ready median (s) | (none after the first blocks) | 19.1 |
| server core-s (whole run) | 6,854 in 1,200 s | 1,177 in 270 s |
| plans waited (worst s) / restarts | 40 (240) / 3 | 14 (93) / 0 |
| fps after start / frame p50 / p99 (ms) | 72.6 / 12.4 / 32.5 | 82.5 / 11.1 / 28.9 |
| frames over 50 ms / over 100 ms a minute | 5.0 / 0.3 | 13.6 / 5.5 (max 1,473 ms) |

- **The car gets past where it was held** (506 m) and drives on through the Loop; it is still held at times (about 40 %
  of the samples) while the next block or a bridge tile comes in at 17 m/s.
- **How the run ended**: at 2.19 km the mod's deck guard braked and held the car 9 m before a bridge whose road tile was
  not loaded, the hold ended after 12 s, the car then drove into the bridge's gap anyway and the guard set it back; the
  test driver took that jump for an unstable vehicle and stopped (`reason: unstable`). So the world still can't keep up
  with 17 m/s at every bridge on this PC, but it is minutes, not 20 minutes, behind.
- **Frames**: more spikes than the base run, but the base run was a paused, held game for 97 % of its time, so the
  numbers are not comparable; these are frames of driving while blocks and road tiles load. One run each.

## 9. `BNGE_LATE_EARLY=1` (late pool beside the live work)

Committed on 2026-12-21 (`2e3c89140`) and never timed until now. Timed here because the wait has a real cost where
there is no stall (Manhattan's first terrain +27 s, the slow line's first block ~45 s later).

`c-car-le1`: one cold car17 drain with `BNGE_LATE_EARLY=1` (no wait), commit `f130642b4`, **stopped by me after ~7 min**
(the drain numbers perfcap printed after the stop are not valid: it took the stopped server for an idle one). By then it
showed the base run's stall: 34 Chicago cells on the rule, no road tile delivered, road tiles running 435 s "busy, not
hung", 14 claim give-ups ("made here after all"), 29 plan waits (worst 240 s). The late pool built only 3 cells' plans
(4205/6088-6090, 1-6 s each). **No effect on the stall** (one run, stopped early).

Why: the late pool learns of a cell only from its `.short` marker, written when a foreground plan of it is stored. The
downtown cells' first plans take 10+ minutes on the rule, so they are not queued until they are done; letting the late
pool run earlier changes nothing for them. Making it work would need the late pool to take the cells planning processes
are *waiting* on (claim waits), which is pool scheduling code upstream is rewriting: not pursued.

## Recommendation for the default

- **Car start in a rail-heavy downtown (Chicago Loop): a non-zero wait is a large win**: ~20 minutes held -> drives on,
  -92 % server work, plans identical to what the server keeps anyway. 30 s held on a slowed connection; 10 s did not.
- **Elsewhere it costs the first rough terrain some seconds** (Manhattan +27 s for the first usable terrain, with the
  roads and graded blocks ~19 s sooner and a third less work).
- So I would hand upstream: **make the default non-zero (30 s on this evidence), or better, make the wait smarter**:
  wait only for cells the server's prefetch is already reading or has queued near the player, and let the provisional
  (rough) block not wait at all, only the graded plans. Either keeps the Manhattan first-terrain time and still removes
  the Chicago stall; neither was built or measured here.
  **Built and measured since: [05](flight-perf-05-lidar-plan-wait.md)**, which keeps both gains.
- Unverified: other PCs and connections (one 4-core PC, one home connection), a blackholed lidar host, Hong Kong and
  German cells (same code path, other sources), whole-world byte identity (plan files compared only).
