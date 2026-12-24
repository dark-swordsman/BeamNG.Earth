# Flight performance: changes tried, in order

The master list of every change tried in the flight performance work, newest last. Each line links to its own
write-up (`flight-perf-NN-short-name.md` beside it): what was changed and why, the runs before and after, and the result.
What actually helped is marked **helped**; changes that did nothing or made things worse stay listed too, so they
are not tried again.

Background, the system map and the baseline runs: [flight-perf-2026-12-19.md](flight-perf-2026-12-19.md).

## How a change is judged

- Every change is measured with `tools/perfcap/perfcap.py` (the same capture each time) on the same route, cache
  state and machine as its baseline, at least 3 runs each side. The comparison table goes into the change's write-up
  (`perfcap.py compare <baseline runs> <change runs>`).
- Test machine unless stated: the living room PC (i7-7700K, 31 GB, RTX 2080 Super at 130 W, BeamNG.drive 0.41.0),
  dev from source. Cold = a fresh copy of the `base` cache; warm = the same cache after one run.
- Result words: **helped** (better than run-to-run noise on the numbers it targets, nothing else worse), **mixed**
  (better on some, worse on others: say which), **no effect**, **worse**, **reverted**.
- Upstream: no PRs. The end product is one write-up for upstream, posted as an issue: this list and the write-ups
  behind it, with what helped first. Fork changes are experiments that prove an idea; upstream implements what they
  choose.

## Changes

| # | Date | Change | Targets | Result | Branch / commit | Write-up |
|---|---|---|---|---|---|---|
| 1 | 2026-12-19 | Road specs kept on their layer object when the layer is on the lidar rule (`BNGE_SPECS_KEEP_RULE=1`) | server CPU, how soon terrain and road tiles are ready | **helped**: -13 % server core-s, drain -33 %, terrain / road tiles ready -29 % (Chicago, drain mode, 3 runs each side); **no effect on the car route** (car17 cold / warm, with 02: total +4 % / -2 %, main process -15 %, far tiles take up the freed time, [car baseline](flight-perf-car-baseline.md)) | perf/flight-investigation | [01](flight-perf-01-specs-on-ruled-layers.md) |
| 2 | 2026-12-19 | Runway smoother's D2'D2 made once per shape, not per lambda (`BNGE_RUNWAY_DTD_MEMO=1`), exact | far-tile CPU (airport grading) | **helped (small)**: far tiles -6 % core-s, terrain ready -15 %; total within noise (Chicago O'Hare start, 3 runs each, on top of 01) | perf/flight-investigation | [02](flight-perf-02-runway-dtd-memo.md) |
| 4 | 2026-12-21 | Planning waits up to 30 s for a cell's lidar before deciding the rule for the run (`BNGE_LIDAR_PREFETCH_WAIT=30`: **upstream's own existing switch, default 0**; no code change) | time to a usable world on a cold dense start, server CPU | **helped (large)**: cold car17 drain 9,482 -> 762 core-s (-92 %), drain 1,528 -> 91 s, terrain ready ~1,199 -> ~50 s, road tiles 62-93 s (none in 20 min before); plans byte-identical to the late pool's kept ones (3 runs each side). **Mixed in Midtown Manhattan** (no stall there): -32 % core-s, roads -19 s, first terrain +27 s (3 runs each). 10 s falls back to the stall on a slowed line (1 run). Game run: the car drives on (1 run) | perf/flight-investigation (switch only) | [car lidar](flight-perf-car-lidar.md) |
| 5 | 2026-12-22 | Plans wait for the lidar as in 4, but the first rough ground doesn't: rough blocks ask no lidar, and after a teleport the photo and graded blocks built ahead are held out of the rough blocks' process until the lidar is read (`BNGE_LIDAR_PLAN_WAIT=30`; replaces 4's switch) | first terrain on a cold dense start, with 4's gains | **helped (large)**: Manhattan first terrain 44.9 -> 6.6 s (4: 71.7 s), -28 % core-s; cold car17 765 core-s, no stall, first rough block 15.5 -> 8.7 s (3 runs each); plans byte-identical to the late pool's. Costs +7 % core-s against 4 in Manhattan. Game run: 6.83 km in 541 s, longest hold left 97 s (1 run) | perf/flight-investigation, `46e1a2aa9`, `a35ad205f`, `cd583be21` | [05](flight-perf-05-lidar-plan-wait.md) |
| 6 | 2026-12-22 | A new ground photo is rebound once for the whole block, not once per ground layer (`terrain.ONE_REBIND`, mod Lua) | frame spikes, everywhere | **helped**: photo update 77 -> 8 ms; Chicago street drive, lost time over 50 ms: warm -25 %, cold -19 % (ranges overlap a little); same picture (3 runs each side, warm and cold) | perf/flight-investigation, `64dcf0248` | [06](flight-perf-06-one-photo-rebind.md) |
| 7 | 2026-12-22 | Rivers and water tiles are checked only against the tunnels near them (`waterguard.NEAR_ONLY`, mod Lua), exact | frame spikes where tunnels are near water | **helped (large)** in downtown Chicago: with 06, frames over 50 ms 13.0 -> 5.9 a minute, lost time -54 %, warm (3 runs; 4 off). No gain where there is no tunnel near water | perf/flight-investigation, `5988c9fb7` | [07](flight-perf-07-water-near-bores.md) |
| 8 | 2026-12-22 | Runway smoother's D2'D2 written from its five diagonals, no matrix product (`BNGE_RUNWAY_DTD_BAND=1`), exact | first ground at an airport start (O'Hare is the usual spawn) | **helped (small)**: with 02, first ground block 22.4 -> 16.7 s (02 alone 18.3), all airport plans 43 -> 2 CPU-s, server -4 % core-s (3 runs each, on top of 01) | perf/flight-investigation, `04c3e8bc2` | [08](flight-perf-08-runway-dtd-band.md) |

Not numbered (no timing runs yet): `BNGE_SPECS_KEEP_SHORT`, `BNGE_RAIL_LIMIT_VEC`, `BNGE_PLAN_LIVE_WAIT_S` /
`BNGE_PLAN_THREADS` (2026-12-21, exact or schedule-only fork experiments, diagnostic counts in
[road stall](flight-perf-car-roadstall.md)). The car start stall turned out to be the lidar rule, and the rule lasting the whole run is the server's
decision policy, not failed reads ([car lidar](flight-perf-car-lidar.md)); change 4 addresses it.
`BNGE_LATE_EARLY=1` (late pool beside the live work, 2026-12-21): **no effect** on the car17 stall (1 run, stopped at ~7 min).
`BNGE_LIDARZ=on` (upstream's lidar answer CDN): no effect today, the CDN has no product for this version (1 run).

Measured, no change made: server memory limits and process counts on a car drive ([car memory](flight-perf-car-memory.md), 2026-12-22).
Max RAM 8 GB peaks at 13.7 GB, 6 GB at 8.1 GB with 22 % less CPU than Auto (3 runs each).

## Flight ideas, parked

Ideas that help only, or mainly, at flight speed or altitude, and cost detail a car player would see. These wait
until general (car) performance is exhausted (dark, 2026-12-20). Numbers are kept so they need not be measured again.

| Date | Idea | Measured | Cost for a car player | Write-up |
|---|---|---|---|---|
| 2026-12-19 | Lidar bridge decks off (`BNE_LIDAR_DECKS=off`, existing switch), e.g. above some height or speed | -33 % server core-s on Chicago, -19 % on Phoenix, no plan waits (drain mode, on top of 01 + 02) | US bridge deck heights inferred, not measured | [03](flight-perf-03-lidar-decks-off.md) |

## Upstream changes to watch (checked 2026-12-21)

**2026-12-23: the rule below no longer holds.** The goal is now a server that peaks at 8 GB or less (10 GB at a push) on any
PC, and a smoother world in game. That needs changes to memory and process layout, so we work as if the open PRs didn't
exist. Our branch now includes upstream `dev` at `8c09ea1d6` (after 1.11.6-beta); no server or mod code differs from `7c283f56b`.

Upstream's owner opened about 108 PRs against `dev` in December, about 60 of them on 2026-12-21 alone. They move
server and launcher Python into `earthfast` Rust with byte-identical output. 1.11.5-beta came out on 2026-12-20, and
dev builds are numbered 1.11.6. Our baselines are older code (see Baselines). Rule: **don't build experiments on code
that a PR is rewriting.** Work beside it, and measure again once the batch is merged. (Upstream PRs are named here by
number only, with no links: see the no-mentions rule in the hand-off notes.)

Their numbers are small benchmarks of single functions. Every PR says "no whole-world / gameplay claim, no in-game
test". Expect faster loading and less memory per worker, not fewer frame spikes. The biggest ones: far cover PR 1912
(23.9 -> 4.5 ms CPU per block, about 17 MiB less peak memory), terrain texture packing PR 1898 (50-65 MB less peak
memory per pack), range reads PR 1914, late road scheduling PR 1881.

| Area | Their PRs | Our status |
|---|---|---|
| In-game mod (Lua: per-frame cost, GC, roads / sea / trees built while a block loads) | checked again 2026-12-22: 92 of 396 open PRs touch `mod/` (`core.lua` 38, `settings.lua` 15, `roads.lua` 14, `trees.lua` 11) | **check per file**: none touches `terrain.setBase` (06; two change other parts of `terrain.lua`). **1765, 1778, 1779 and 1780 carry the same rewrite of `waterguard.lua`** (07): water under bridges too, still every tunnel piece tested on a tunnel change. 07's idea still fits, its patch wouldn't apply |
| `FarPhoto.write`, `SeaDem.sample`, airport plans made in every process, `runwaygeom.py` (our 02) | none | **free to work on**; studied 2026-12-21 ([hotspots](flight-perf-hotspots-farphoto-seadem-airports.md)): `SeaDem.sample` was airport planning, and after 02 each hotspot has ~1-5 % left. Bounded 2026-12-22: season grade 3 % (dropped), airports up to 7 % and ~8 s of the first ground (led to 08) |
| `roads.py` | 1884, 1895, 1903, 1913 change ring / range mapping, part keys, bridge chains, tunnel portals | our 01 (`_road_specs_kept`) doesn't overlap; check again before rebasing |
| `blockcache.py` | 1866 | our 01 touches one line; check before rebasing |
| Worker pools, watchdog, memory gates, worker sizing | 1856, 1886, 1889, 1897 | measure with existing switches (`--workers`, `BNGE_TASKS_PER_CHILD`); **no code changes** until merged |
| CPU split and loading boost (the affinity bug, our fork issue 9) | 1892 ports the policy and keeps the same decisions, so the bug stays | **hold**; check again after merge |
| Far terrain horizon, visibility, cover | 1896, 1905, 1912 | hold |
| Road warm-ahead / late road scheduling | 1871, 1881, 1911 | hold |

When the batch is merged (not in 1.11.6-beta, released 2026-12-22: that release equals our base 7c283f56b apart from a test file, so all runs so far measure the released code): update `dev`, rebase this branch, run the baselines again (chi-low50 drain,
plus the car route car17, cold and warm), and check 01 and 02 still apply and still help.

## Baselines

| Name | Date | Route / profile | Cache | Commit | Runs |
|---|---|---|---|---|---|
| chi-low50 game | 2026-12-19 | Chicago O'Hare -> Loop, 150 m, 50 m/s (`profiles/chicago_low50.json`), with the game | cold (base copy) | 5377f6054, 6c9296931 | chi-low50-c1, chi-low50-r1 |
| chi-low50 replay | 2026-12-19 | the recording of chi-low50-r1 played to the server alone | cold (base copy) | 95a450ec4 | chi-replay1..3 (server PSS / CPU spread 1-3 %) |
| chi-low50 drain | 2026-12-19 | that recording's first 90 s, then the server drained to idle (`replay --drain --seconds 90`): fixed work | cold (base copy) | b0ee3c406 | d-chi-base1..3 (core-s ±3 %, drain ±7 s) |
| car17 game | 2026-12-21 | Chicago downtown street loop at ground level, 17 m/s (`profiles/chicago_car17.json`), with the game: held by the edge guard after 506 m for ~19 min | cold (base copy) | 35cd5b850 | car17-r1 ([write-up](flight-perf-car-baseline.md)) |
| car17 drain cold | 2026-12-21 | that recording's first 120 s, then drained (`replay --drain --seconds 120 --drain-max 2400`) | cold (base copy) | 35cd5b850 | c-car-base1..3: 9482 core-s mean (-2 / +3 %), drain 1528 s (±1 %), terrain ready 1199 s |
| car17 drain warm | 2026-12-21 | the same, on each cold run's cache again | warm | 35cd5b850 | w-car-base1..3: 613 core-s (±1 %), drain 46 s, terrain ready 57 s, road tiles 66 s |
| car17 builds-cold | 2026-12-21 | car17 drain on c-car-base1's cache, built outputs removed, downloads kept (lidar points re-read: never kept on disk) | builds-cold | 35cd5b850 | bc-car1: 9803 core-s, drain 1569 s, terrain ready 1184 s: same as cold ([road stall](flight-perf-car-roadstall.md)) |
| car17 drain cold, prefetch wait 30 s | 2026-12-21 | car17 drain with `BNGE_LIDAR_PREFETCH_WAIT=30` | cold (base copy) | 2e3c89140 | c-car-pw1..3: 762 core-s mean, drain 91 s, terrain ready ~50 s ([car lidar](flight-perf-car-lidar.md)) |
| man17 drain cold | 2026-12-22 | Midtown Manhattan car loop (`profiles/manhattan_car17.json`, recording man17-r1), 120 s cut, drained | cold (base copy) | f130642b4 | m-car-base1..3: 1,195 core-s, drain 208 s, first terrain 45 s; wait 30: m-car-pw1..3 808 core-s, 77 s, 72 s ([car lidar](flight-perf-car-lidar.md)) |
| car17 / man17 drain cold, plan wait 30 s | 2026-12-22 | the two drains above with `BNGE_LIDAR_PLAN_WAIT=30` | cold (base copy) | a35ad205f | c-car-plw1..3: 765 core-s, drain 72 s; m-car-plw1..3: 865 core-s, drain 88 s, first terrain 6.6 s ([05](flight-perf-05-lidar-plan-wait.md)) |
| street17 game | 2026-12-22 | Chicago streets, 6.48 km at 17 m/s (`profiles/chicago_street17.json`), with the game, plan wait 30 s | warm / cold | 878fecf01, 5988c9fb7 (w4) | w1..4: 13.0 frames over 50 ms a minute, 311 ms lost a minute; c1..3: 9.4, 301 ([car frames](flight-perf-car-frames.md)) |
| car17 builds-cold, lidar kept | 2026-12-21 | the same with the lidar answers (`roadz/`) kept too | builds-cold, no lidar download | 35cd5b850 | bcl-car1: 647 core-s, drain 57 s, terrain ready 59 s, road tiles 74 s: the stall is the lidar rule ([road stall](flight-perf-car-roadstall.md)) |

## Write-up template (`flight-perf-NN-short-name.md`)

```markdown
# NN: <change in a few words> (<date>)

## What and why
<the problem it targets, with the baseline numbers that show it; the code changed (files, the idea)>

## Runs
<machine, route / profile, cache state, commits; the perfcap compare table, baseline vs change>

## Result
<helped / mixed / no effect / worse, by how much on which numbers; what it costs (memory, detail lost, risk)>

## For upstream
<general or flight-only; what upstream would need to do to adopt it (the idea, where in their code, risks)>
```
