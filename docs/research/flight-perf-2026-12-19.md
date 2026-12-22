# Flight performance investigation (started 2026-12-19)

Local working notes for dark's fork (not for a PR as is). Goal: understand BeamNG.Earth's RAM and CPU cost and its
behaviour when short of RAM, then make it lighter for low/fast and high flight. Every number here states machine,
build and method; anything not measured is marked **[not measured]**.

Changes tried, in order, and what each did: [flight-perf-changes.md](flight-perf-changes.md). Tools and levers to
isolate costs: [flight-perf-levers.md](flight-perf-levers.md).
Progress and to-dos: the fork's issues, milestone "Performance improvements" (dark-swordsman/BeamNG.Earth/milestone/1).
Capture tool: `tools/perfcap/perfcap.py` (record / summary / compare).

## Machine and builds

- PC: AMD Ryzen 7 5700X3D (8 cores / 16 threads), 62 GB RAM, RTX 3080 10 GB, CachyOS (kernel 7.3), BeamNG.drive
  0.40.6 native Linux.
- Game currently runs the launcher AppImage **1.11.3-beta** (server log 2026-12-15). Latest stable is 1.11.4-beta
  (2026-12-17); `dev` is at `7c283f56b` (1.11.5 release prep, 651 commits past what this fork had on 2026-12-13).
- Measurements must say which of these ran.

## What we already know

From BeamNG.Flight (`../BeamNG.Flight/docs/quirks/beamng-earth.md`, issue #112), all on 1.11.3:

| Case | Observation |
|---|---|
| Low and fast, uncached dense area (Chicago, ~111 mph) | 15-30 fps; main thread ~92 % busy; Earth's "perf drop" line: roads ~145 ms and sea+trees ~139 ms over 5 s; engine: ~16.5 ms GE Lua + ~5 ms Lua GC a frame |
| 737 at 30,000 ft, ~420 kt, Denver | 42 fps, frame 21.6 ms median / 36.7 p95 / 90 max, GPU wait < 1 ms: CPU bound. Earth scopes modest on average (sea+trees 1.6, far 0.7, net 0.7, world 0.6 ms) but spiky (world 76, sea+trees 26, net 21, far 12 ms worst) |
| Cached Denver | runs fine |
| Load / catch-up boost | widens server affinity onto the game's cores (upstream #1643, still open) |
| Rebase | hitch on fast jets (Flight #43), not investigated |

## System map (from code reading at `7c283f56b`; not yet measured)

### Server memory budget (`server/budget.py`, `memwatch.py`, `pools.py`, native `membudget.rs`)

- Whole-server limit, "Max RAM" setting (`BNGE_MAX_RAM_GB`). Auto: a third of RAM below 22 GB (min 1.5 GB); 60 %
  from 22 GB up, capped at 24 GB. **On this 62 GB PC Auto = 24 GB for the server alone.**
- Tiers by that limit: desktop / small (< 20 GB) / lean (< 10 GB) / emergency (< 6 GB). Each shrinks per-process
  caches (DEM tiles, map-data MB, imagery, PMTiles, sea cells), process counts and far-field density (`FAR_K`, far
  texture size).
- When over the limit: `memwatch` sets `OVER_LIMIT`; background pools (far tiles, far buildings) hand out one job at a
  time; bursts stop; workers over a ceiling shed caches (`maybe_shed`) or get their pool rotated (`ROTATE_MB`).
- Code comments record desktop peaks: a cold 40 mph Midtown drive, server peak 19.2 GB with 4 road processes, 21.9 GB
  with 6 (2026-11-13, upstream's 16-thread PC). A road process is "~1-1.5 GB".
- Every worker process keeps its **own** caches (DEM, map data, imagery): the RAM cost scales with process count.

**Hypothesis to test:** "falls apart when RAM is tight" is the shed / rotate / gate path: caches dropped, then
re-read and re-decoded from disk (the comments record minutes of re-decoding on a Steam Deck), with far-tile pools
throttled to one job, so loading falls behind exactly when a plane needs it ahead.

### Server processes and threads

- Process pools: block workers (`blockworker.py`), road-tile processes (desktop: 3 / 4 / 6 by threads and RAM,
  `ROAD_PROCESSES_BY_CPU`; this PC: 16 threads, so 4 if RAM allows), far-tile workers (`WORKERS = 3` while driving,
  more as a burst), far buildings. Plus ~20 thread pools in `earthd.py` (heightmap, base photo, ground-ahead, sea,
  map UI, ...) and per-source fetch pools (DEM 16, imagery, PMTiles).
- CPU placement: `cpupin.py` (server share of cores, the player's core limit) and the load / catch-up boost (#1643).

### Existing altitude awareness

- `follow.altitudeHold`: the terrain block stops following high above the ground (`core.lua` ~2526).
- `FLY_TEX_EYE_M = 300` (`earthd.py`): above 300 m over ground, far textures refine by eye height.
- Nothing found yet that drops roads, trees, props or furniture by altitude or speed. **[to confirm]**

## Measurement plan

Tools already in the repo:
- `tools/perf_watch.py`: per second, frame times, hitch split by engine subsystem and mod part, sim speed vs wall
  clock, player speed / height, server backlog, CPU and RSS of game, server and each worker. Writes `report.md`.
- `tools/drive.py`: scripted per-frame drive with a JSON profile; supports flight (`alt`, `vz`). Same route, same run.
- `tools/session_report.py`: per-session load times and problems from the server log.
- The in-game profiler (`docs/RUNTIME_PROFILER.md`): costs ~30 ms a frame with its window open; collapse it.

Runs (each repeated, cold and warm cache noted):

1. **Idle baseline**: spawned and settled, cached area. RSS per process (game, server, each pool), Lua memory, frame.
2. **Low and fast**: `drive.py` flight profile, ~150 m AGL at 50 and 100 m/s over an uncached dense city.
3. **High and fast**: ~9 km at ~220 m/s.
4. **RAM starved**: runs 1-2 with the server in a cgroup memory cap (`systemd-run --user --scope -p MemoryMax=...`)
   at e.g. 8, 4, 2 GB, and separately with the Max RAM setting at those values, to see which mechanism degrades:
   sheds, rotations, swap, OOM, re-decode time.
5. **CPU**: per-thread CPU from `/proc` for server and workers during 2-3 (the roadmap says use this, not the
   wall-clock sampler); main-thread GE Lua split by Earth scope.

Output: one table per part (server processes, pools, caches, mod, Lua GC) with RSS and CPU under each run.

## Test rig (decided 2026-12-19)

- Runs go on the **living room PC**, not dark's desktop: Intel i7-7700K (4 cores / 8 threads), 31 GB RAM, RTX 2080
  Super capped at 130 W, CachyOS, BeamNG.drive **0.41.0**. 2560x1440.
- **dev from source**: `~/src/BeamNG.Earth` there (clone of the fork's `dev`, `7c283f56b`), `install.py` run 2026-12-19
  (mod copied into the game, `.venv` on the system's **Python 3.14.10**, not the release builds' 3.12: Python-side CPU
  may differ). Server started with `start.py -- --status-interval 1` as the user unit `bne-server`; output in
  `~/src/bne-server.out`. Harness runs on that PC (`tools/perf_watch.py`, `tools/drive.py`), output in `~/perf/`.
- Game's MCP server turned on there (`enableMcp: true` in `settings.json`, backup `settings.json.bak-before-mcp`).
- Server's Auto memory limit there: **18.8 GB**, desktop tier.
- No outside CPU cap there (dark's desktop uses `../BeamNG.Flight/dev/cpucap.py`, a cgroup quota; the living room
  PC's `bne-server` cgroup has `cpu.max = max`). Earth's own pinning puts the server on CPUs 2,3,6,7 (half the
  threads) at idle; load / catch-up boosts may widen that (#1643). Runs on dark's desktop must say whether cpucap
  was on.
- The game there has a **30 fps limit on** (`fpsLimit 30`): frame rates there measure the cap. Use CPU frame time.

## Open decisions (for dark)

- The 30 fps cap on the living room PC: remove it for the runs, or keep it and measure CPU time only.
- Uncached test area: a city not yet in the cache (Chicago was used before).

## Findings log

### Run idle1 (2026-12-19, living room PC, dev `7c283f56b`, 30 fps cap on)

Spawn place (Mount Whitney area, 37.470, -118.474), standing still, `perf_watch.py --minutes 3`, started ~1 min after
the level reported ready. **Not settled**: the far field was still loading (50/520 tiles at the start) and the server
backlog averaged 241 (peak 479), because the server had just cut the cache back ("revisit cut back: 12252 packs ...
removed, 1.80 GB left") after the version change.

| | Value |
|---|---|
| Frames | 5193 in 180 s, 29 fps average (the 30 fps cap); median per-second p99 34.7 ms |
| Spikes > 50 ms | 2, both Lua, both in the mod's `net` scope (37 ms each, 58 and 51 ms frames) |
| CPU frame time (`$fps::cpuTime`, one read after) | 5.2 ms |
| GPU 2080 S (one read after) | 34 % busy, 55 W of 130 W |
| Game process | CPU 67 % of one core average, 103 % peak; RSS up to 2.9 GB |
| Server + workers (11 processes) | CPU 124 % average, 203 % peak; RSS up to 7.0 GB summed (shared pages counted more than once) |

First lead: a single `net` scope taking 37 ms in a frame while loading. To look at: what `net` does per message
(decoding big replies in one frame?).

### perfcap runs (2026-12-19, living room PC, commit `5377f6054`, no fps cap, no outside CPU cap)

Captured with `tools/perfcap/perfcap.py`; raw folders on that PC in `~/perf/runs/<label>`.

**base-idle1**: the empty `base` cache filling at the spawn place (37.470, -118.474), standing, 180 s.
106 fps, frame p50 9.4 / p99 14.7 ms, max 83; engine CPU 4.8 ms, GPU wait 5.1 ms. Game PSS 3.7 GB. Server PSS 5.4 GB
mean / 6.3 max (fartile 1.6, roadtile 1.6, earthd 1.4, block 0.5 GB), CPU 142 % of a core mean. Again a `net` spike
(43 ms in one frame).

**chi-low50-c1**: cold (copy of `base`), teleport to O'Hare (ready 15 s after), 10 s settle, then
`profiles/chicago_low50.json` (150 m over the start ground, 50 m/s, 25 km to the Loop, 519 s; drive kept 99.4 % of
nominal speed).

| | Whole run | After the first 15 s |
|---|---|---|
| fps | 96.7 | 98.8 |
| frame p99 / max | 19.8 / 2139 ms | 18.3 / 455 ms |
| frames > 50 / > 100 ms a minute | 3.2 / 1.4 | 1.9 / 0.2 |

- The worst frames (1.4-2.1 s) are in the first 10 s: the harness spawning its test car (PhysicsAndVLUA, FramePresent)
  and the world arriving. Hence `frames_after_start`.
- In flight: a 455 ms frame (FramePresent 432 ms, sea+trees 11 ms) at t=113 s; a 132 ms frame (RenderShadows 95 ms).
- Engine CPU 11.3 ms mean (16.3 p95; 4.8 idle). GPU wait 1 ms: **CPU bound** in flight. Mod parts' means are small
  (roads 0.46, gc 0.31, sea+trees 0.23, net 0.17 ms a frame) but with maxima of 42-46 ms (roads, net, world).
- **Server memory**: PSS 11.7 GB mean, **15.6 GB max** (block 2.8, earthd 2.8, fartile 2.9, roadtile 2.3, farbuildings
  0.9 GB). MemAvailable fell to 7.2 GB; swap used 0.7 -> 2.2 GB.
- **Server CPU**: 384 % mean, p95 400 %: **saturating the 4 threads it is pinned to** (CPUs 2,3,6,7). The catch-up
  boost came on ("118 mph; next block asked 2.1 s ago") and asked for "more cores", but on 8 threads it stays on the
  same 4.
- **The world did not keep up** (session_report on the run's log): terrain block median 9.2 s but p95 122 s (queued up
  to 115 s); terrain ready median 83 s; provisional blocks median 58 s; road tiles median 99 s, worst 274 s (working
  84 s median: the build itself, not the queue); 10 road tiles not ready after 90 s; 17 waits on cell plans, worst
  140 s; 17 stack dumps (watchdogs for slow plans / road tiles), no worker deaths or stalls.

So on this 4-core PC at 112 mph the game's frame rate holds (~97 fps) and the problem is the **server**: CPU bound on
its share of the cores, the world arriving minutes late. dark's desktop showed the opposite (15-30 fps, GE Lua heavy):
likely because a faster server delivers far more to the game, whose per-arrival cost then shows. To check on the same
route on the desktop later (cpucap noted).

**chi-low50-w1** ("warm": the same cache again right after c1, same profile, commit `e4651132a`). It was not really
warm: c1 had fallen so far behind that it built only 12 road tiles over the route; w1 built **154** (road tile median
6.8 s, terrain median 7.0 s), so the server still ran at 350 % CPU and the game got far more to draw:

| | c1 cold | w1 "warm" |
|---|---|---|
| fps (after start) | 98.8 | 87.6 |
| frame p99 | 18.3 ms | 25.7 ms |
| frames > 50 ms a minute | 1.9 | 6.9 |
| engine CPU mean / p95 | 11.3 / 16.3 ms | 12.8 / 21.5 ms |
| mod maxima: world / net / roads / sea+trees | 43 / 46 / 42 / 16 ms | 135 / 107 / 54 / 25 ms |
| server PSS max | 15.6 GB | 16.6 GB |
| swap used max | 2.2 GB | 4.1 GB |
| MemAvailable min | 7.2 GB | 5.7 GB |

- **The game's frame cost grows with how much of the world arrives.** A slow server makes the game look smooth; a
  faster one (or a filled cache) shows the mod's arrival cost (world, net, roads, sea+trees maxima). This is likely why
  dark's faster desktop showed 15-30 fps over Chicago while the 4-core PC holds ~90.
- 2 terrain requests timed out (`terrain request N failed`, `TERRAIN_STUCK_S` in `prepare_terrain`).
- A real warm cache needs the route built completely first (fly it slowly, or replay until done); one fast cold pass
  is not enough.

### Server replay validated (2026-12-19, 4-core test PC)

`chi-low50-r1`: a cold Chicago low50 flight with `BNGE_HOST=on BNGE_HOST_RECORD=DIR` (the game's messages recorded,
220 KB). Game side and server load matched c1 (fps after start 95.4 vs 98.8, engine CPU 11.3 vs 11.3 ms, server CPU
377 vs 384 %, PSS max 17.0 vs 15.6 GB); world built differed (46 vs 12 road tiles): cold runs are noisy on loading.

`chi-replay1`: that recording played to a server alone (`perfcap.py replay`, real time, fresh `base` copy, normal
asyncio connection):

| | c1 (game) | r1 (game) | replay1 (no game) |
|---|---|---|---|
| server PSS mean / max | 11.7 / 15.6 GB | 12.8 / 17.0 GB | 12.3 / 17.5 GB |
| server CPU mean | 384 % | 377 % | 363 % |
| terrain block median / p95 | 9.2 / 122 s | 9.3 / 69 s | 9.9 / 92 s |
| terrain ready median | 83 s | 50 s | 45 s |
| road tiles built (median) | 12 (99 s) | 46 (10 s) | 69 (8.4 s) |

**The replay reproduces the server's load.** Caveat: it is open loop: the game's acknowledgements arrive at their
recorded times, out of step with this server's sends, so 12 terrain requests were abandoned during the replay
(`pools.Abandoned`) where the real run had none mid-run. Use replays for server memory and CPU; read loading times
with care. (replay1's per-pool split was lost to a sampler bug, fixed in `95a450ec4`; replays 2-3 for the noise.)

**Replay noise baseline** (`chi-replay1..3`, same recording, each on a fresh `base` copy, commit `95a450ec4` for 2-3):

| | replay1 | replay2 | replay3 | spread |
|---|---|---|---|---|
| server PSS mean | 12.35 GB | 12.44 GB | 12.31 GB | ~1 % |
| server PSS max | 17.46 GB | 17.62 GB | 17.48 GB | ~1 % |
| server CPU mean | 363 % | 358 % | 367 % | ~3 % |
| roadtile / fartile / block / earthd / farbuildings PSS mean | - | 3.40 / 3.39 / 2.71 / 2.64 / 0.88 GB | 3.23 / 3.40 / 2.75 / 2.63 / 0.87 GB | |
| terrain ready median | 45 s | 43 s | 25 s | large |
| road tiles built (median) | 69 (8.4 s) | 75 (7.5 s) | 92 (6.2 s) | large |

- **Server memory and CPU repeat within 1-3 %**: an experiment that moves them more than ~3 % is real.
- World loading drifts better run after run (no state outside `--cache-dir` carried over: checked the data folder and
  the game's temp): most likely the network side warming (remote hosts, the OS page cache). Loading-time comparisons
  need a builds-cold cache (downloads kept), issue 2.
- Where the server's ~12.3 GB (mean) goes, by pool: road tiles 3.3, far tiles 3.4, terrain blocks 2.7, main process
  2.6, far buildings 0.9 GB.

### Memory grows with distance until the server's own limit sheds caches (replays 2-3)

Server PSS over a replay (chi-low50, 4-core test PC, Auto limit 19.2 GB): 6 GB at 60 s, 9 at 120 s, 10 at 180 s,
12.5 at 240 s, 15 at 300 s, 17 at 360 s: **~2 GB a minute at 112 mph, close to linear, no plateau of its own**. At ~7
min the memory watch hit "17559 MB of 19207: caches dropped where over 2183 MB" (each pool's caches), then ~16.4 GB
with one far-tile process fewer (11 -> 10). The flattening is the budget machinery, not saturation.

Processes (memwatch at 4.5 min): road tile 3 x ~1.45 GB, far tile 4 x ~1.14 GB, terrain block 2 x ~1.6 GB, main 2.6
GB, far buildings 0.95 GB.

CPU per pool (core-seconds over the 10 min replay, ~2,200 in all; the server saturates its 4 threads from ~60 s):
terrain blocks 790-860 (~37 %), main 470-490 (~22 %), road tiles 340-400, far tiles 335-385, far buildings 175-190.

Consequences:
- Peak memory is set by the limit; what to compare is the **growth rate** (PSS at the checkpoints) and **where the
  CPU goes** (core-seconds per pool). Both show in a 2.5-3 min replay (`perfcap.py replay --seconds 180`): the quick
  test. Full replays confirm.
- On a machine with less RAM the limit comes sooner and the sheds start earlier and repeat: a candidate for "falls
  apart when RAM is tight" (issue 5).
- Terrain blocks take the most CPU, in flight at 150 m too (the collidable ground block around the player).

### Where the server's CPU goes: py-spy over a short replay (chi-prof1, 2026-12-19)

Method: the chi-low50 recording replayed for 180 s to a server alone (fresh `base` copy), `sudo py-spy record --pid
<earthd> --subprocesses --rate 50 --nonblocking --format raw --duration 170` (on-CPU samples only; a Rust kernel's
time counts in the Python function that called it), read with `tools/perfcap/stacks.py` (roles from the pools'
process names). 62,391 samples. Not a timing run (py-spy's overhead).

| Pool (share of all samples) | Inclusive: what the time is spent in | Self: hottest functions |
|---|---|---|
| earthd main (31.6 %) | background helper tasks (`revisit.task`'s wrapper, which tracks download faults: it contains the next ones) 65 %: `RoadZ._read` (lidar road heights) 24 %, vegetation build 10 %, sea carving 9 %; `make_tile` 6 % | `RoadZ._read.fetch` 20.5 %, `FarPhoto.write` 3.7 %, `SSLSocket.read` 3.7 %, `SeaCarver._build_cell` 2.3 % |
| terrain blocks (26.8 %) | grading warm-up (`Grader.warm` -> cell plans -> road stage) 53 %; **railway grading** (`railways.grade_plans` -> `railprofile.beds`) 44 % | `_road_specs` 16.8 %, `WorldFrame.enu_to_geodetic` 8.4 %, `Dem.sample` 3.9 %, `_rust3` 3.7 % |
| far tiles (22.3 %) | `far_global_tile` 70 %; `FarPhoto.write` 34 %; far geometry 31 % (sea DEM sampling 26 %, **airport grading** 24 %) | `FarPhoto.write` 34.1 %, `dnp.matmul` 22.6 % |
| road tiles (12.5 %) | vegetation tiles (`veg_geo`) 35 %; road geometry 36 %; bridge profiles 20 % | `dnp.matmul` 14.8 %, `_road_specs` 5.6 % |
| far buildings (6.8 %) | `far_items` 71 %; road specs 35 %; buildings 27 % | `_road_specs` 20.2 %, `dnp.matmul` 9 % |

Leads (not yet verified):
- **`roads._road_specs` is hot in every pool** (blocks 16.8 %, far buildings 20 %, road tiles 5.6 %, main and far
  tiles too): one function, many callers. Memoization or a Rust port could pay everywhere.
- **`dnp.matmul`** (the deterministic numpy helper) is 23 % of far tiles, 15 % of road tiles: maths through a
  slow-but-exact path.
- **Railway grading is 44 % of the terrain-block pool** on this route (Chicago is rail-dense) and airport grading 24 %
  of far tiles (the route starts at O'Hare): place-dependent, so check other routes before generalizing.
- **The main process** spends most of its CPU in background helper tasks (lidar road heights first): work the event
  loop's process does beside serving the game. (Corrected: `revisit.task` is a wrapper for such tasks, not cache
  saving.)
- For flight specifically: railway beds, road grading and close vegetation are near-ground detail a plane at 150 m
  barely sees.

**Second route: Phoenix** (`phx-low50-r1` recorded game flight, cold: server PSS mean 14.1 / max 17.2 GB, CPU 387 %,
2,035 core-s; `phx-prof1` py-spy over a 180 s replay of it). Rail-light, inland, no airport at the start.

| Pool (share) | Inclusive | Self |
|---|---|---|
| earthd main (30.8 %) | helper tasks 65 %: `RoadZ._read` 22 % (+ its prefetch loop 6.5 %), map data decode 7.5 %, vegetation 7.4 % | `RoadZ._read.fetch` 19.1 %, `SSLSocket.read` 3.9 % |
| far tiles (28.2 %) | far global tiles 47 %, far tiles 37 %, global geometry 33 %, **`SeaDem.sample` 28 %** | `dnp.matmul` 25 %, `genground.generate` 9.4 %, `FarPhoto.write` 9.2 % |
| terrain blocks (21.4 %) | block build 26 %, grading warm-up (cell plans) 27 % | `_road_specs` 7.7 %, `dnp.matmul` 6 %, `genground.generate` 5.4 % |
| road tiles (12.5 %) | | `dnp.matmul` 14 %, `_road_specs` 7 % |

General across both routes (Chicago and Phoenix):
- **Lidar road heights (`RoadZ`, LAZ decode in Rust) take ~20-24 % of the main process**, plus its prefetch loop.
- **`SeaDem.sample` takes ~26-28 % of far tiles even inland** (Phoenix has no sea): the far field samples the sea
  floor model everywhere.
- **`dnp.matmul` (Rust, fixed order) is 14-25 % of far and road tiles** on both routes.
- Road grading warm-up is a big share of the terrain-block pool on both; railway grading (44 % in Chicago) is
  place-specific, as is airport grading (O'Hare start).
- `_road_specs` (Rust `RoadRules.road_specs`) is lower in Phoenix (7-8 %) than Chicago (17-20 %).

### Feature levers on a 180 s replay: a CPU-bound server spends its time whatever is off (sweep q-chi-*, 2026-12-19)

Method: the chi-low50 recording replayed for 180 s to a server alone, a fresh `base` copy each, one earthd option
each (`sweep.sh chi-low50-r1`, commit `357e1e879`). Three baselines give the noise.

| Run | Server PSS mean / max (MB) | Server core-s | earthd core-s | block | far tiles | road tiles | far bldg | terrain ready median (s) |
|---|---|---|---|---|---|---|---|---|
| base1 / base2 / base3 | 5280 / 9707, 5247 / 9235, 5372 / 9299 | 524, 531, 531 | 164, 163, 159 | 180-192 | 86-91 | 59-65 | 22-24 | 56, 62, 62 |
| `--trees off` | 5238 / 9268 | 531 | **130** | 219 | 94 | 59 | 23 | 56 |
| `--buildings off` | 5141 / 8786 | 530 | 162 | 202 | 100 | 60 | **0** | 60 |
| `--sea off` | 5389 / 9465 | 531 | **132** | 210 | 102 | 59 | 21 | **52** |
| `--sidewalks off` | 5277 / 9315 | 531 | 161 | 188 | 82 | 73 | 21 | 63 |
| `--traffic off` | 5484 / 10097 | 524 | 163 | 165 | 90 | 77 | 23 | 61 |
| `--airports off` | 5857 / 9296 | 558 | 184 | 201 | 93 | 51 | 23 | **39** |
| `--gas-stations off` | 5315 / 9292 | 531 | 155 | 200 | 79 | 71 | 20 | 66 |
| `--lod-k 1.5` | 5435 / 9523 | 530 | 157 | 185 | 81 | 80 | 21 | 63 |
| `--road-processes 2` | 5248 / 9228 | 531 | 156 | 193 | 91 | 61 | 24 | 60 |

Findings:
- **Total server CPU does not move (524-558 core-s, 291-310 %)**: the server is saturated on its 4 pinned threads,
  so whatever a lever saves, queued work fills. A fixed-length run cannot show a lever's saving in core-seconds;
  only where the time goes moves. Method fixed: `perfcap.py replay --drain` (frames stop at the cut, the connection
  stays until the server is idle: fixed work, so core-seconds and the drain time compare).
- What did move, beyond the baselines' spread: trees off and sea off each take ~30 core-s (~20 %) off the main
  process (the vegetation and sea-carving helper tasks seen in the profile), which the block pool then uses. Sea off
  readies terrain sooner (52 s vs 56-62). Buildings off removes the far-buildings pool (~23 core-s).
- `--airports off` readied terrain much sooner (39 s vs 56-62) on this O'Hare start: airport grading is on the
  terrain's path there. Place-specific.
- **Memory hardly moves with any feature**: PSS mean 5.1-5.9 GB, max 8.8-10.1 GB in 180 s. What grows is not one
  feature's output: per-process caches and the pools themselves (see the memory section). The levers to test for
  RAM are the pools' count and their caches, not features.

### Rust or Python? py-spy --native over the same replay (chi-prof-native, 2026-12-19)

Method: as chi-prof1 with `--native` (blocking mode: py-spy stops each process to read it, fell 274 s behind,
30,175 samples, mostly from the main process; few from the workers: block 714, road tiles 194, a late pool 771).
Each sample put where its innermost frame runs: earthfast (Rust), numpy, a Python frame, or a wait/lock (thread
idle). earthfast is stripped, so the Rust side has no function names. Shares of busy samples (waits left out):

| Process | Rust (earthfast) | numpy | Python |
|---|---|---|---|
| earthd main (busy part) | ~80 % | ~10 % | ~11 % |
| terrain blocks | 73 % | 18 % | 7 % |
| road tiles | 54 % | 31 % | 14 % |
| late pool | 44 % | 34 % | 21 % |

Findings:
- **The server's CPU is mostly Rust already**: in the worker pools Python glue is 7-21 % of busy time; numpy (array
  marshalling and the remaining array maths) is 18-34 %. Rewriting the Python in C++ or Rust would win at most that
  share; doing **less work** (what a plane does not need, made once instead of per process) is the bigger lever.
- Of the main process's Python-frame samples, 85 % are `Condition.wait` (idle threads); the largest real Python cost
  is `perfstats._pss_parts` (the server reading its own processes' memory, ~5 % of its Python samples).
- Small sample counts for the workers (blocking mode): directional, not precise.

### Feature levers again, as fixed work (drain mode, d-chi-*, 2026-12-19)

Method: the chi-low50 recording's first 90 s replayed, then the connection kept until the server is idle (CPU under
25 % of a core for 15 s): `perfcap.py replay --drain --seconds 90` (`drain.sh`), fresh `base` copy each, commit
`b0ee3c406`. Core-seconds are now the cost of a fixed amount of world.

| Run | Server core-s | Drain after the cut (s) | PSS mean / max (MB) | block | far tiles | earthd | road tiles |
|---|---|---|---|---|---|---|---|
| base1 / base2 / base3 | 715 / 686 / 726 (mean 709) | 177 / 164 / 173 | ~7060 / 10610-10924 | 244-276 | 184-187 | 140-146 | 65-69 |
| `--trees off` | **644 (-9 %)** | 162 | 6803 / 10465 | 233 | 180 | 125 | 58 |
| `--sea off` | 676 (-5 %) | 159 | 7027 / 10497 | 264 | 182 | 117 | 68 |
| `--buildings off` | 696 (-2 %, noise) | 161 | 6722 / 10302 | 278 | 183 | 138 | 57 |
| `--road-processes 1` | 676 (noise) | **186 (slower)** | **6457 / 9891** | 270 | 181 | 145 | 43 |
| `--lod-k 1.5` | 681 (noise) | 172 | 7130 / 10813 | 239 | 185 | 138 | 68 |
| BNGE_SPECS_LOG=1 | 707 | 166 | 7012 / 10827 | 275 | 183 | 138 | 63 |

Findings:
- The baselines' spread is ~±3 % in core-seconds and ±7 s in drain: drain mode resolves a ~5 % change.
- **No feature switch is a big lever**: trees off saves ~9 % of the server's work, sea ~5 %, the rest are in the
  noise. Where the work is: **terrain blocks ~37 %** (cell plans: road grading), **far tiles ~26 %**, main
  process ~20 %, road tiles ~9 %. Levers to test next are inside those: the block's plan making and the far field.
- `--road-processes 1` saves ~0.6 GB of PSS (one fewer ~0.6-1.3 GB process) at a ~12 s longer drain: RAM vs
  latency, as expected.
- `--lod-k 1.5` (coarser far field) changed nothing measurable in far-tile cost on this route.

## State and next steps (2026-12-19 ~23:30, for the next session)

Changes so far ([flight-perf-changes.md](flight-perf-changes.md)), Chicago drain mode, cumulative: server work
709 -> 404 core-s (-43 %), drain after the cut 171 -> 51 s (-70 %), terrain ready 31 -> 13 s, no plan waits.
- 01 road specs kept on lidar-ruled layers (-13 %, general);
- 02 runway smoother's D2'D2 memo (small, exact, airports);
- 03 lidar decks off (-33 % on top): a flight trade-off, parked (dark, 2026-12-20: general car performance first).

Priority (dark, 2026-12-20): general car performance first; flight-only ideas parked. Next:
0. A car-speed route (a drive through a dense city at road speed, recorded once, replayed in drain mode) as a
   baseline beside the flight ones; 01 and 02 measured on it.
   **Done 2026-12-21**: [flight-perf-car-baseline.md](flight-perf-car-baseline.md). Cold downtown start: car held ~20 min,
   9,482 core-s for 120 s of recording (13x the flight's 90 s); 01+02 no effect there; leads: plan making, specs on
   fault-marked layers, road tile worker restarts, warm-cache recompute.
1. Profile again with 01 + 02 on (03 left off: parked) (`EARTH_ENV="BNGE_SPECS_KEEP_RULE=1 BNGE_RUNWAY_DTD_MEMO=1 BNE_LIDAR_DECKS=off"
   profile_run.sh ...`): the next hotspot. Known candidates: `FarPhoto.write` (22 % of far tiles), `SeaDem.sample`
   (~30 % of far tiles, inland too), `WorldFrame.enu_to_geodetic` / `_rust3` in blocks, airport plans made in every
   process (22x O'Hare).
2. Memory: the RAM levers are pool count and per-process caches (features do not move PSS). Try `--workers`, the
   memory limit tiers, `BNGE_TASKS_PER_CHILD` in drain mode.
3. Game-side check of 01 + 03 (a real flight with the game; frames, spikes), and a look at a lidar bridge with 03.
4. Steam offline switch in `earth-perf.sh` still untested with the game.

Tools: `perfcap.py replay --drain --seconds 90` (fixed work), `drain.sh REC CUT RUN "ARGS" "ENV" NOTE`,
`profile_run.sh` (now `EARTH_ENV` passes through), `BNGE_SPECS_LOG=1` (callers and why). Scripts in
`~/.claude-workspace/scripts/earth-perf/`. Fork issues #1-6, #8-10; nothing upstream until dark says.
