# Car start in downtown Chicago: why roads and terrain stall for 20 minutes (2026-12-21)

Follow-up of [flight-perf-car-baseline.md](flight-perf-car-baseline.md): a cold car start in downtown Chicago
(profile `chicago_car17`, recording `car17-r1`) held the car ~20 min on the test PC (i7-7700K, 4C/8T). Method, machine
and route as there. Change list: [flight-perf-changes.md](flight-perf-changes.md).

Work in progress; sections are filled as runs finish.

## A. Players get this too: the measured code is the release

- The measured commit (`35cd5b850`, this branch) sits on upstream `dev` at `7c283f56b`. From `7c283f56b` to the
  release tag `v1.11.6-beta` (`a025bbd5c`, the latest release), the only change under `server/`, `native/` and `mod/`
  is `server/tests/test_portcheck.py` (74 added lines, a test). So the server and mod code measured here is 1.11.6-beta's;
  the fork's experiments are behind switches that default to off. No release-vs-dev replay was needed.

## C. Road specs made again thousands of times on fault-marked layers

From `s-car-specs` (car17, 300 s replay, `BNGE_SPECS_LOG=1`, not a timing run): 8,197 makings; by reason `cell`
188 (70 s of thread time), `lidar_rule` 4,639 (170 s), **`marked` 3,370 (81.5 s)**, of which 2,239 on marked layers
alone and 1,131 on marked layers also on the lidar rule. The worst single layer object was made 518 times (one
process). Callers: rail crossings (`railways._road_crossings` 2,364, the rail lambda 996), bridge specs 1,299, road
joints 1,256, vegetation road masks 664.

**Why.** A layer is *marked* (`roads._mark`, `_bnge_short`) once anything on it was made short of something (a
download not there yet). From then on, by design, no making on it ends clean: every inner memo making on it ends with
reason `"layer"` and calls `revisit.fault(here=True)`, and every value read back from its short side replays its fault.
`_road_specs_kept` keeps specs only when the making had no fault, so on a marked layer the specs are never kept, and
every caller makes them again until the map data decodes a new copy of the layer (`STAND_IN_S` later). The log shows
the same fault count on every making of one layer (e.g. 332 makings, each `faults=7`): the faults are the same replays
each time, not new download failures. Rail crossings ask for the specs of every cell for every rail node
(`railways.crossings` inside `level_bridges`, inside `railprofile._make_node`), so a marked downtown layer is asked
hundreds of times.

**The fix tried (fork experiment, `BNGE_SPECS_KEEP_SHORT=1`, default off).** While specs are made, count the faults that
are replays of values already kept on the *same* layer object: its short side (`_short_get`, `_short_rows_get`), the
marked layer's own inner makings (`_making`, reason `"layer"`), a cell memo made on its lidar rule (`_cell_memo`), its
level rows on the rule (`_level_memo`). If every fault of the making was such a replay (and no TTL answer was read), the
next making would read exactly the same inputs, so the specs are kept on the layer's side table (`_specs_short`) and
handed to the next caller with the same kinds of fault replayed (here and/or lidar). A fault of anything else (a
download, a neighbour layer's value, a TTL answer) and they are made again as today. Nothing is stored on disk or shared
between layers or processes; the side table dies with the layer object. Commit `5a909e1b5`.

Why this is the same output: the specs are a pure function of the layer's memo values (`_spec_inputs`, `_raw_flat`,
`_regional_unpaved`, `_marking_states`, lane flow), the land cover function and module constants. Once each of those is
kept on the layer (clean or on its short side), it is what every later reader gets; the only inputs that can change
between two makings are those read with a fault that is not such a replay, and those makings are not kept. The fault
seen by the reader is replayed, so nothing built from these specs is kept either (as today).

Tests (`server/tests/test_specs_keep_short.py`, 6 tests): on a marked layer, off makes the specs again on every call and
on hands back the first ones (no new making), with equal specs field by field, for plain, land-cover and measured-width
specs; the reader still sees a fault; a making with a fault of anything else, a TTL answer, or a replay of another
layer's value is made again; an unmarked layer is unchanged. Related modules pass with the switch off and on
(test_roads_refresh, test_lane_context_memo, test_c1_plus, test_c2a, test_road_marking_profiles, test_seatretry,
test_designs, test_german_roads, test_railways). No cache key or format is involved (nothing stored).

## A (cont.). Downloads vs building: the stall is building

`bc-car1`: the same cold car17 drain (120 s cut, drained, commit `35cd5b850`) on a **builds-cold** cache: a copy of
`c-car-base1`'s cache after its runs, with the built outputs removed (`revisit/`, `plans/`, `blocks/`, `seacarve/`,
`roadwidth/`, `share/`, `imagery/fin*`, the lidar answers `roadz/v3/dem*`, session files), the downloads kept (DEM, map
data, mirror, imagery sources, gravity, airports, turbines, lidar metadata `roadz/v3/ept*`). One run (a second was
stopped: the first answered the question).

| | cold base mean (3) | builds-cold (1) |
|---|---|---|
| server core-s | 9482 | 9803 |
| drain after the cut (s) | 1528 | 1569 |
| terrain ready median (s) | 1199 | 1184 |
| provisional block median (s) | 603 | 597 |
| block / far tile / road tile / main core-s | 3205 / 2939 / 1968 / 1253 | 3273 / 3372 / 1850 / 1171 |
| plans waited (worst s) | 42-50 (240) | 57 (240) |
| plans "made here after all" (c-car-base1 vs bc-car1) | 24 | 26 |
| workers restarted | 4-6 | 4 |
| downloads in the run | ~560 MB (lidar 293, map data and imagery ~270) | 291 MB (lidar only) |

**Removing the map-data and imagery downloads changed nothing**: the same ~20 min to terrain, the same server work.
The lidar point clouds were downloaded again (1,327 requests, 291 MB): the server never keeps the points on disk,
only the per-cell answers made from them (`roadz/v3/dem*`), so a builds-cold cache without those answers reads the
points again. The lidar prefetch ended 1,470 s (builds-cold) and 1,527 s (cold) after its first request.
A further run keeping the lidar answers too (`bcl-car1`, no lidar download) is below.

## B. Why downtown cell plans take minutes, and why road workers restart

### What the logs show (c-car-base1, cold; the same in bc-car1, builds-cold)

1. **One block worker claims the four downtown cells and plans them on four threads of one process.** At the first
   block, `grading._plan_missing` plans the missing cells "at once on up to `PLAN_THREADS` (4) threads", each thread
   taking the cell's cross-process claim (`plancache.claim`). The planning is Python and numpy, so the four threads
   share one interpreter lock: four cells at the speed of about one core, each claim held for the time of all four.
   The stack dumps at 60 s show the four `plans_N` threads of that process in railway grading
   (`railways.grade_plans` > `railprofile.beds` > `_make_node` > `level_bridges` / `profile`).
2. **Everyone else waits, then gives up and plans the same cells.** Road tiles and far tiles that need those cells
   wait in `plancache.claim` (`xproc.once`: `WAIT_S` 90 s, then up to `LIVE_WAIT_S` 240 s while the holder is alive).
   At 240 s each "made here after all": 24 such give-ups in c-car-base1, 26 in bc-car1. In the profile run each
   downtown cell was being planned by up to **five processes at once** (the block worker, two far-tile and two
   road-tile workers). On a 4-core PC this makes every one of them slower, the holder included. The comment on
   `LIVE_WAIT_S` describes this very cascade for central London on a 4-thread PC (2026-11-13); downtown Chicago takes
   longer than 240 s, so it happens anyway.
3. **The first making is far slower than the same plans made later.** The holder still held cell 14/4203/6089 ~12 min
   after it started (15:51, "still at it"). The same cells' plans built again later by late work (once everything
   around was done) took 65, 1.1, 20, 3.7 s.
4. **Road worker restarts are the road-tile watchdog, not memory.** Server memory stayed far under its limit (9.9 of
   19.2 GB at 15:43; 0 sheds). The pool restarts a road tile's processes when its job is past its time and the
   processes are idle (580 s and 880 s in c-car-base1: 2.7 and 1.6 s CPU in the last minute, i.e. sitting in the
   plan-claim wait), or past 3x its 300 s whatever they do (900 s in bc-car1, a tile with 496 s of CPU in it, thrown
   away). The rebuilt tile claims the same cells and waits again. So the restarts are a symptom of the plan stall:
   the watchdog takes a long claim wait for a hang. (Pool / watchdog code is being rewritten upstream: diagnosed, not
   changed here.)

### Where the CPU goes (profile)

`p-car-bc1`: py-spy at 20 Hz over the server and all its children for 410 s of a car17 replay on a builds-cold copy
(commit `35cd5b850`, not a timing run; 59,899 samples; `tools/perfcap/stacks.py --under _make_node`).

| Role | share of all samples | under cell planning (`_plan_cell`) | under rail node making (`railprofile._make_node`) |
|---|---|---|---|
| block workers | 42.7 % | 90.8 % | 74.5 % |
| far tiles | 21.7 % | 64.8 % | 32.4 % |
| main process | 15.1 % | (lidar reads 22 %, sea carving 9 %) | |
| road tiles | 14.6 % | 76.9 % | 52.1 % |
| far buildings | 5.9 % | | |

Cell planning is about 64 % of all server samples in those 7 minutes, for a handful of downtown cells; the far-tile
and road-tile share of it (~25 % of all samples) is mostly the duplicate planning of point 2.

Inside rail node making in the block workers:

| Under `_make_node` | share |
|---|---|
| `parts` > `level_bridges` > `limit_near` (height limits near a level crossing) | 29.4 % |
| `profile` > `grade_plans.ground` > `_elev_decked` (ground heights along the rails) | 22.1 % |
| `parts` > `level_bridges` > `level_bridge` (is a short rail bridge over level ground) | 12.7 % |
| `parts` > `level_bridges` > `crossings` (the roads that cross: road specs per cell) | 7.7 % |
| `road_underpasses` > road specs | 2.5 % |

Self time in block workers: `dnp._binary` 11.9 %, `roads._seg_dist` 7.9 % (both mostly `limit_near`), `_road_specs`
5.4 %. `_road_specs` is also 8.6 % of far-tile and 10.8 % of road-tile self time.

Why rail nodes cost so much downtown: Chicago's Loop has the elevated L and many rail bridges and height-limited
underpasses. `level_bridges` tests every short rail bridge against every road crossing it, and for each candidate
`limit_near` loops in Python over every height-limit line in the window (`roads._seg_dist` once per line). Nodes are
memoised (`railprofile._NODES`) only when made complete: a node made while anything it read was short (the lidar rule
while lidar points are still downloading, a fault-marked layer) is made again by the next reader.
