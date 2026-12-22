# Car start in downtown Chicago: why roads and terrain stall for 20 minutes (2026-12-21)

Follow-up of [flight-perf-car-baseline.md](flight-perf-car-baseline.md): a cold car start in downtown Chicago
(profile `chicago_car17`, recording `car17-r1`) held the car ~20 min on the test PC (i7-7700K, 4C/8T). Method, machine
and route as there. Change list: [flight-perf-changes.md](flight-perf-changes.md).

## Summary

- **Players get this**: the measured server and mod code equals the latest release, 1.11.6-beta (only a test file differs).
- **It is the lidar, not road grading as such, and not download bandwidth.** The same cold start with every download
  and build output removed *except the lidar answers* (`bcl-car1`) had terrain ready in 59 s instead of ~1,190 s,
  road tiles in 74 s (none in 20 min before), 647 server core-s instead of ~9,500, no plan herd, no restarts: about
  what a fully warm cache costs (613 core-s). Removing the map-data and imagery downloads too but making the lidar be
  read again (`bc-car1`) changed nothing against cold.
- **Mechanism**: while a downtown cell's lidar (USGS 3DEP point clouds) is not read, its roads are planned on the
  *lidar rule*, and nothing made on the rule is kept: railway profile nodes, rail ground heights, road specs, the
  plans themselves. In 300 s of cold replay 4,997 of 5,000 rail node makings were not kept (4,947 for lidar faults):
  188 distinct nodes made ~27 times each, one 170 times. Downtown Chicago is rail-heavy (the L), so each cell plan
  makes hundreds of nodes, each again and again. A block worker holds the four downtown cells' claims for 10+ min; after
  the 240 s claim wait, up to five processes plan the same cell at once on a 4-core PC; the road-tile watchdog kills
  waiting or long-running road tiles (4-6 restarts). Most lidar bytes arrive in the first 1.5 min (208 MB by 92 s),
  but 3-4 cells fail to read and are retried with back-off (60, 120, 240 s ...); the last lidar read landed at
  1,524 s, close to when terrain finally came. Why those reads fail is logged only at debug level: not found yet.
- **Road specs re-made on fault-marked layers** (C): a marked layer faults every making, so specs are never kept. Fork
  experiment `BNGE_SPECS_KEEP_SHORT` keeps them when every fault was a replay of the same layer's kept values: spec
  makings 7,980 -> 2,702 in 300 s, spec thread time 298 -> 170 s. Exact by construction; timing effect not measured
  (see D).
- **Not done**: the timing runs for the fork experiments (D), stopped here because the cause moved from CPU hot spots
  to the lidar rule. Next steps are at the end.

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

## A (cont.). Builds-cold with the lidar answers kept: the stall is gone

`bcl-car1`: the same drain on a copy of `c-car-base1`'s cache with the same built outputs removed **except `roadz/`**
(the per-cell lidar answers, which stand for the point clouds the server never keeps on disk). One run, commit
`35cd5b850`.

| | cold base mean (3) | builds-cold (bc-car1) | builds-cold, lidar answers kept (bcl-car1) | warm base mean (3) |
|---|---|---|---|---|
| server core-s | 9482 | 9803 | **647** | 613 |
| drain after the cut (s) | 1528 | 1569 | **57** | 46 |
| terrain ready median (s) | 1199 | 1184 | **59** | 57 |
| road tile median (s) | none in 20 min | 1371 (1 tile) | **74** | 66 |
| block / far tile / road tile / main core-s | 3205 / 2939 / 1968 / 1253 | 3273 / 3372 / 1850 / 1171 | 269 / 183 / 102 / 74 | 254 / 162 / 96 / - |
| plans waited (worst s) | 42-50 (240) | 57 (240) | 14 (56) | 11-12 (54) |
| "made here after all" | 24 | 26 | 0 | |
| workers restarted | 4-6 | 4 | 0 | |
| lidar downloaded | 293 MB | 291 MB | 4 MB (71 requests) | |

So nearly all of the 20-minute stall and of the ~9,000 extra core-s comes from building while the lidar answers are
missing; with them present, building everything else from scratch costs about what a warm cache costs. (Caveat: one
run each; the downloads of map data and imagery were present in both builds-cold runs.)

Lidar read timeline in c-car-base1 (`lidar prefetch` lines): 16 cells and 110 MB at 16 s, 50 cells and 208 MB at 92 s,
61 cells (4 failed) and 284 MB at 497 s, the last cells at 1,524-1,527 s (72 cells, 1 failed, 294 MB). A failed cell is
queued again after `PREFETCH_RETRY_S` x 1, 2, 4 ... (`roadz.py`); the failure reason goes to `log.debug` only.

### Rail nodes on the lidar rule are made again and again (diagnostic)

`d-car-logs`: a 300 s cold car17 replay (no drain, not a timing run, commit `e483d6037`) with `BNGE_RAIL_NODE_LOG=1`
(fork log: every `railprofile._node` making, kept or not) and `BNGE_SPECS_LOG=1`.

- 5,000 rail node makings, **3 kept**. 4,947 of the 4,997 not kept had lidar faults (the lidar rule), 50 other faults.
- 188 distinct nodes: each made ~27 times on average; the worst (node 24,-7) 170 times.
- 928 s of thread time in node making (wall time in the planning threads, GIL waits included) against 884 server
  core-s over those 300 s: the planning threads spend nearly all their time remaking rail nodes.
- About 1,000-1,600 node makings a minute, all 5 minutes long.

Why not kept: `railprofile._node` keeps a node only when its scope is complete (`b.complete`); on the lidar rule it
never is, by design ("not kept, so the build made again on the full DEM makes the node again too"). The same holds for
the rail ground-height memo (`railways.grade_plans.ground`) and for road specs on rule layers (change 01 covers those).

## D. Fork experiments and their measurement

| Experiment | Switch | Commit | Exact? | Tested | Measured |
|---|---|---|---|---|---|
| Road specs kept on a fault-marked layer when every fault was a replay of its own kept values | `BNGE_SPECS_KEEP_SHORT=1` | `5a909e1b5` | yes (by construction; equal specs in tests) | `test_specs_keep_short` (6) | diagnostic only, below |
| Height-limit test in one call over all limit segments | `BNGE_RAIL_LIMIT_VEC=1` | `e483d6037` | yes (elementwise formula; boundary tests) | `test_rail_limit_vec` (3) | not measured |
| Plan claim live wait / cells planned at once per process | `BNGE_PLAN_LIVE_WAIT_S`, `BNGE_PLAN_THREADS` | `4659c8a97` | same plans, other schedule | none (constants only) | not measured |

`d-car-ks` (300 s cold diagnostic like `d-car-logs`, plus `BNGE_SPECS_KEEP_SHORT=1`):

| | d-car-logs (off) | d-car-ks (on) |
|---|---|---|
| spec makings: cell / lidar rule / marked | 205 / 4,796 / 2,979 | 193 / 1,202 / 1,307 |
| spec makings in all | 7,980 | 2,702 (and 4,669 handed back from the side table) |
| spec thread time (s) | 298 | 170 |
| server core-s in the 300 s (fixed length, not comparable as a saving) | 884 | 859 |

The remaining marked makings mostly have one or two faults that are not counted as replays (e.g. `faults=8`,
`replays=6`): replay sites not instrumented, or real faults from outside the layer (lane flow from neighbour cells),
which stay remade as they should.

**No timing runs were made** for these experiments (the planned interleaved batch, `batch-d.sh`: 3 cold drains each of
`KEEP_SHORT + LIMIT_VEC` and of the claim policy). They target CPU spent on the lidar rule, and the lidar-kept run shows
that removing the rule removes ~93 % of the work; a ~25 min drain each is better spent on the rule itself first.
None of them is added to the change list as a result.

## What to try next (proposed, not done)

1. **Why do 3-4 lidar cells fail, and how long do they keep the rule?** A cold diagnostic with `roadz` at debug level
   (the failure reason, which cells), and the times each downtown cell left the rule. If the failures are timeouts
   under a saturated CPU or connection, a sooner retry for a cell a waiting plan wants would end the stall early.
2. **Keep rule-made rail nodes on the layers they read** (as 01 does for specs): a node made with lidar faults only,
   keyed by the identities of the layer objects it loaded (a layer keeps its rule for its life, so a new decode with
   the lidar reads anew). Exact on 01's premise. Measure in drain mode, 3 runs each side.
3. **The project's lidar answer CDN** (`lidarz.py`, `BNGE_LIDARZ=on`, off unless the CDN switch file says so): if it
   has Chicago's cells, a cold start never takes the rule there. One diagnostic run would show whether records arrive.
4. **The claim herd and the watchdog** (upstream rewrites pools and the watchdog: proposal only): a waiter past
   `LIVE_WAIT_S` that plans the cell again doubles the CPU of a cell that is slow because of point 2; and the
   road-tile watchdog takes a road tile waiting in a plan claim for a hang. Worth reporting with these numbers.
5. Then the CPU hot spots inside rail nodes (`limit_near` 29 %, `_elev_decked` 22 %, `level_bridge` 13 % of node
   time), measured on a cold start where the rule still applies to some cells.

## Not verified

- One run each of builds-cold and lidar-kept builds-cold, one place, one machine (4C/8T), one connection.
- The lidar read failures' cause; whether failures or just the read order keep the downtown cells on the rule.
- No game run: replays only. The game's 20-minute hold is from the earlier recording (car17-r1).
- The fork experiments' effect on time to terrain, drain time or core-s: not measured (diagnostic counts only).
- Byte identity of a whole world with the experiments on: not checked (unit tests compare specs and limit answers).
