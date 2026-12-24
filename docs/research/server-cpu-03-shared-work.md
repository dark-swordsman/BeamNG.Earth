# Server CPU 03: the main process, and work done twice

2026-12-24, branch `perf/shared-work` (from 8bc34e3fc). Scope: the main process, what passes between processes, the
disk caches, and the same thing worked out more than once in a session.

**In short:** ten switches, all off by default, each with the old code kept. None has been run in the game or in a
whole server replay yet: every gain below is for the part alone. The largest are road tiles rebuilt for nothing (42 core-s
of one 1,675 core-s drive), the tunnel search under every ground question, and lakes and rivers rastered several times.

How to read the numbers:
- **Desktop**: Ryzen 7 5700X3D, niced, a few cores, other work running beside it. Thread or process CPU unless it says wall.
- **Drive trace**: one cold downtown Chicago game drive on the test PC (i7-7700K), 605 s, 1,675 core-s for the server. One run.
- **Older profiles**: a street drive elsewhere sampled at 20 a second, and Chicago at 50 a second. Other commits, one run each.
- *Estimate* marks everything that was not measured.

## What was built

### 1. Road tiles rebuilt with the same result: `BNGE_SKIN_STATE_HOLD`

The question was why one run had 113 road tile builds for 82 tiles. In the drive trace it was worse:

| Builds of 77 road tiles | Number | CPU | Result |
|---|---|---|---|
| First build | 77 | 249 core-s | |
| Road surface alone, again | 128 | 41.8 core-s (53.5 s of road worker time) | all 128 the same bytes |
| Whole tile again (dropped, then wanted again) | 15 | 8.2 core-s | same files, all 15 |

**Cause:** the weather source answered "too many requests" once and was then left alone for 15 minutes. Without weather a
tile's road state (snow, wet) is unknown, so *every* road surface was marked unfinished, and each unfinished tile is
built again after 3, 6, 12 ... 120 s. No input had changed. The 113-for-82 run's log was not looked at.

**Now:** when the road state is the only thing missing, the tile waits until that state changes. It is checked every
second, so a tile is also rebuilt sooner once the weather arrives (at most about 1 s later, before up to 120 s). A tile short of anything else, or
inside a rebase swap, keeps the old retries.

- Saves up to those 41.8 core-s, 2.5 % of that drive, and only while the weather source is out. With weather it saves little.
- Lost: the first two repeats also sent the same surface to the mod again, in case it had failed to apply it. Finished tiles
  never had that safety net; held ones no longer do either.
- The 15 whole rebuilds remain: an unfinished surface is not kept on disk. `BNGE_SKIN_KEY_SHOWN` covers that.
- **For past and future measurements:** a run whose log says `road state forcing ... unavailable` has this extra work in it.

### 2. Tunnels searched under every ground question: `BNGE_COVER_BOXES`

Asking for the ground height tested every point against every tunnel near. Now the tunnels' boxes are tested first.
This runs in all processes (blocks, road tiles, plans), but only matters where there are tunnels.

| Downtown Chicago, desktop, 3 repeats | Before | After |
|---|---|---|
| Ground of a 1 km block, 2 m apart | 956-1,148 ms | 114-121 ms |
| 100 m tile | 20-42 ms | 5 ms |
| Road strip | 13 ms | 5 ms |
| 13 water plans along the drive (1 run, under a profiler) | 22.9 s | 9.6 s |

Same hashes, same messages.

### 3. Lakes and rivers: `BNGE_SEA_WINDOWS`, `BNGE_SEA_ONCE`

Each map cell gets a raster of its water. Every lake, however small, was worked on in the whole 1,088 x 1,088 raster.
And several processes built the same cell at once. In the older street drive profile these builds were about 1,630 samples, ~80 core-s,
spread over the main process and seven workers.

- `BNGE_SEA_WINDOWS`: each lake and river in a window round it. All 96 kept Chicago cells: 9.5-10.5 s -> 4.6-5.5 s (3 repeats),
  same bytes.
- `BNGE_SEA_ONCE`: one process builds, the others wait for the file (10 s at most). At a coast the steps before the sea floor are
  shared too, so nobody waits for the slow sea depth service.

| Four processes want the same 60 cells, desktop, 3 repeats | CPU, all four | Slowest finished after |
|---|---|---|
| Before | 31.4-34.4 s | 8.1-9.5 s |
| Windows | 16.5-20.0 s | 4.4-5.4 s |
| Once | 11.8-13.8 s | 7.0-8.4 s |
| Both | 8.6-8.7 s | 3.9-4.0 s |

The values are equal in all twelve runs. (A raster read back from its file differs from a fresh one in how "no value" or zero is
written, before and after alike.) Four processes at the same moment is the worst case; how often it happens in a drive was not counted.

### 4. Road map layers: `BNGE_ROADS_ONCE`, `BNGE_LANE_JOINTS`, `BNGE_LANE_ROWS`

The drive trace shows 313 full makes of a cell's road layer for about 249 stored cells.

- `BNGE_ROADS_ONCE`: one process makes a layer, the others wait for its file (3 s at most).
- `BNGE_LANE_JOINTS`: a layer needs its neighbours' lane ends, and every process read and joined the whole neighbours for them.
  They are now left in a small file for the run (34 cells: 136 kB).
- `BNGE_LANE_ROWS`: for motorway lanes, every way of the cell was unpacked a second time; now only the motorways.

| 35 Chicago cells, desktop | Before | After |
|---|---|---|
| One process, `LANE_ROWS` (4 repeats) | 56-61 ms a cell | 41-50 ms |
| One process, `LANE_JOINTS`, first / later process | 56-61 ms | 46-48 / 31-36 ms |
| Three processes at once, all three switches (3 repeats, CPU of all) | 7.9-11.7 s | 3.5-3.9 s |

Same bytes for every layer. For the drive this is an *estimated* 15-20 core-s, about 1 %.

### 5. Main process

| Switch | What | Measured (desktop) |
|---|---|---|
| `BNGE_TUNNEL_SPOT` | A teleport solved every tunnel of the area to learn whether the spot is inside one; now only those within 40 m | 11.7 s CPU, 14.2 s wall -> ~15 ms (1 run, under a profiler). Same floor at 416 spots, 70 of them in a tunnel. The drive trace has 15.6 core-s in these threads just after the teleport |
| `BNGE_RIVER_CLEAR` | Rivers' distance to roads for the water plan, each cell's road segments kept | Setting up 16 cells: 543-582 -> 72-82 ms, ~19 ms once kept (5 repeats). Asking 2,000 points is slightly slower: 133-162 -> 164-181 ms |
| `BNGE_MEMWATCH_LIGHT` | The memory watch reads the cheap counters and does a full reading every 30 s or after a real change | One reading of a 1.5 GB process 16.65 -> 0.064 ms (9 reads, median). An older profile had the watch at ~38 ms per second. It can move the moment caches are dropped under a memory limit |

## Looked at and left

| Idea | Why not |
|---|---|
| Plans made twice | None: 29 plans, 29 different cells |
| Signs, far tiles, block photos made twice | Signs repeat at no cost, world-scale far tiles repeat 2.4 core-s; block and near far jobs carry no place in the trace, so not known |
| Snow ground files in a quicker format | 0.63-0.70 ms each, ~900 files, once a session: under 1 s on the desktop |
| Decoding the cell archive once for all | ~0.5 % at most |
| Town outlines read again | ~2-3 core-s |
| Workers hashing the code at start | ~0.4 core-s a process |

## Best ideas left (all estimates)

1. **AI road graph:** 13 builds, 160 core-s, about every 30 s over nearly the same area. The largest repeated item of all. Building only the new strip, or
   less often, belongs with the road work.
2. **Lidar point files where the map archive has no ready answer:** ~80 core-s of the main process in the older street drive (none in Chicago).
   Points near cell edges are fetched and decoded once per cell; sharing them may save ~10 core-s and some downloads.
3. **Nine cells planned round the level's default start before the teleport:** ~18 core-s in the drive trace, thrown away.
4. **Water plans repeated every 15 s with nothing changed:** ~5-10 core-s.
5. **An Ontario photo service is asked for Chicago:** 38 requests, almost all refused after 30-120 s each. Costs waiting threads, not CPU.
6. **1,145 small catalogue requests** to the map data host in the first minutes of an empty cache.

About 35 core-s of the main process between 80 and 160 s after the start are not explained. A profiled replay on the test PC was
queued but cancelled: its turn was hours away.

## Not covered

- Nothing was run in the game, and no whole server run compares before and after. The savings overlap and must not be added up.
- `SKIN_STATE_HOLD`: tested with made-up results and a controlled clock, not with a real weather outage.
- `SEA_ONCE` on a real coast: tested with a stand-in sea floor only. With natural depth bands on it does nothing.
- `ROADS_ONCE` / `SEA_ONCE`: a killed builder is tested; a builder that is alive but very slow only by the wait limits. Windows was not tested.
- With `SEA_ONCE` on, `test_seacarve.test_without_bathymetry_not_cached` fails: it counts map reads for the second build, which
  sharing removes. The sea depth is still asked for again. With the switch off all pass.
- Merging: `test_env_keys.py` conflicts with every other branch (lists of switches); `grading.py` with `perf/ground-cpu`
  (`BNGE_ZONES_NEAR` solves part of the same tunnel cost: compare it with `COVER_BOXES`); `roadlayercache.py` with `perf/shared-store`.
- No native code was changed, so no new kernel is needed.

## Lines for the index

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Road surfaces not rebuilt while the weather is missing | `BNGE_SKIN_STATE_HOLD` | 128 identical rebuilds, 42 of 1,675 core-s in one drive without weather | built | [cpu-03](server-cpu-03-shared-work.md) |
| Tunnels under a ground question found by their boxes | `BNGE_COVER_BOXES` | 1 km block's ground 956-1,148 -> 114-121 ms (downtown) | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Lakes and rivers worked on in windows | `BNGE_SEA_WINDOWS` | 96 cells 10 -> 5 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| A water raster built by one process for all | `BNGE_SEA_ONCE` | four processes at once, with the line above: 31-34 -> 9 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| A road layer made by one process for all | `BNGE_ROADS_ONCE` | three processes at once, with the two below: 8-12 -> 3.5-3.9 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Neighbours' lane ends shared | `BNGE_LANE_JOINTS` | 56-61 -> 31-36 ms a cell in later processes | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Motorway lanes from the motorways' rows alone | `BNGE_LANE_ROWS` | 56-61 -> 41-50 ms a cell | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Teleport solves only the tunnels at the spot | `BNGE_TUNNEL_SPOT` | 11.7 s CPU -> 15 ms a teleport beside tunnels | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Rivers' distance to roads kept per cell | `BNGE_RIVER_CLEAR` | 543-582 -> 72-82 ms per set-up | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Memory watch reads the cheap counters | `BNGE_MEMWATCH_LIGHT` | 16.65 -> 0.064 ms a reading | isolated | [cpu-03](server-cpu-03-shared-work.md) |
