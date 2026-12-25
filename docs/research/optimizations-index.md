# Index of every optimisation

One line each: what it does, its switch, what it gained, its state, where to read more. Everything is **off by default** and has its own
switch, so versions can be swapped, unless a line says otherwise. Longer list of the numbered changes:
[flight-perf-changes.md](flight-perf-changes.md). How the results will be handed over: [handoff-plan.md](handoff-plan.md).
**What data the server keeps and other ways to keep it: [server-data-guide.md](server-data-guide.md).**

**State:** `drive` = measured in whole runs, number of runs in brackets · `isolated` = same output and timing shown for the part alone · `built`
= unit tests only, no gain measured · `no gain` / `worse` = tried, leave off · `design` = not built.
Test PC: i7-7700K (4 cores, 8 threads), 31 GB. Drive: downtown Chicago. RAM is the peak of all server processes.

**The totals so far, first visit (cold):**

| Setup | Peak RAM | CPU | Runs |
|---|---|---|---|
| Original | 17.1 GB | 1,218 core-s | 3 |
| All workers + our switches | 12.9 GB | 1,183 | 3 |
| Few workers + our switches, no limit | 8.1-8.4 GB | 904-922 | 2 |
| Original, 8 GB limit (does not hold) | 13.4 GB | 1,269 | 4 |
| Few workers + our switches, 8 GB limit | 6.6-7.0 GB | 978 | 3 |

**In the game, everything on (2026-12-24)**, two rounds, details in [big-test-chicago.md](big-test-chicago.md):

| Setup | Peak RAM | Server CPU | Terrain ready, median |
|---|---|---|---|
| Original | 15.4-15.5 GB | 1,857-1,988 core-s | 18-19 s |
| Everything on, 16 GB limit | 10.3-11.2 GB | 1,120-1,125 | 8 s |
| Everything on, 8 GB limit | 6.9-7.4 GB | 1,030-1,034 | 6-8 s |

**Newer work, replays of that drive without the game** (cold, 300 s, 8 GB limit, being profiled, 1 run each; compare them only with each
other):

| Version of 2026-12-24 | Peak RAM | CPU |
|---|---|---|
| The setup above + shared work and shared store | 6.8 GB | 907 core-s |
| + ground, photos, far tiles, railways | 7.1 GB | 827 |
| + roads, signs, traffic graph, chains | 7.3, 7.2 GB | 726, 723 (the same run twice) |
| + main process, ground planning (smaller merged plans) | 7.0, 7.0 GB | 681, 671 |
| the third version, without railways | 6.7 GB | 668 (-8 %) |
| the third version, without buildings | 7.2 GB | 631 (-13 %) |

Same scenery and same picture as the original once loaded; standing fps unchanged ([game-smooth-03](game-smooth-03-memory-setup-in-game.md)).

## Server: number of workers and limits

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Fewer worker processes (2 block, 2 road, 1 far, 1 late) | `BNGE_LAYOUT=...` or `fit` | the biggest one: ~35 % RAM, ~23 % CPU on top of the other switches | drive (2, few workers without a limit) | [02](server-ram-02-process-layout.md) |
| Limit divided over processes and their caches | `BNGE_MEM_CAPS` | makes the 8 GB limit hold, with few workers | drive (3, together) | [06](server-ram-06-bounds.md) |
| Cache sizes set by hand | `BNGE_MEM_CAP_MB` | part of 17.1 -> 12.9 GB | drive (3, together) | [06](server-ram-06-bounds.md) |
| Far jobs start only when there is room | `BNGE_MEM_ADMIT` | part of the 8 GB setup | drive (3, together) | [06](server-ram-06-bounds.md) |
| More caches dropped when over the limit | `BNGE_SHED_MORE` | part of the 8 GB setup | drive (3, together) | [06](server-ram-06-bounds.md) |
| Late worker watched like the others | `BNGE_WATCH_LATE` | part of the 8 GB setup | drive (3, together) | [06](server-ram-06-bounds.md) |
| Memory watch reads the cheap counters | `BNGE_MEMWATCH_LIGHT` | 16.65 -> 0.064 ms a reading | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Fewer worker processes, but the far buildings keep theirs | `BNGE_LAYOUT=fit-bld` | with `fit` they wait behind the first road tiles: Tokyo 2 building jobs in 5 min, with this 129 in the first one; peak 5.6 -> 5.4 GB | Tokyo (1 each) | [recordings](recordings-2026-12-25.md) |
| Three road workers kept instead of two block workers | `BNGE_LAYOUT=fit-roads` | ground 20-27 s later | worse | [06](server-ram-06-bounds.md) |

## Server: memory held

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Dropped map layers really let go | `BNGE_MAP_RELEASE` | -0.8 GB | drive (3) | [01](server-ram-01-what-fills-it.md) |
| Less of the cell archive kept | `BNGE_CIP_LEAN` | part of 17.1 -> 12.9 GB | drive (3, together) | [01](server-ram-01-what-fills-it.md) |
| One copy of fixed tables for all workers | `BNGE_SHARED_TABLES` | part of 17.1 -> 12.9 GB | drive (3, together) | [01](server-ram-01-what-fills-it.md) |
| Freed memory given back after a job | `BNGE_TRIM_JOB_S=2` | part of 17.1 -> 12.9 GB | drive (3, together) | [06](server-ram-06-bounds.md) |
| Map text without padding | `BNGE_LAZY_TAGS` | map loads -55 %, trees ~26 s instead of ~80-240 s | drive (3) | [07](server-ram-07-sharing-road-layers.md) |
| All map text once, with a small number a row (covers `BNGE_LAZY_TAGS`; needs our kernel) | `BNGE_TEXT_CODES` | recorded Chicago jobs: 76-92 MB less in each process, CPU even, every output identical; whole runs below | isolated | [guide](server-data-guide.md) |
| Road ends as one sorted number table instead of two dictionaries per layer (needs our kernel) | `BNGE_ROAD_ENDS` | recorded Chicago jobs: 63 MB less at the peak of a road tile process, 16 MB in a block process, CPU even, every output identical; whole runs below | isolated | [guide](server-data-guide.md) |
| A road layer just written is read back from its shared file, instead of keeping the one in memory | `BNGE_LAYER_ADOPT` | this line and the next two together, recorded Chicago jobs: 173 MB less held in a road process, 83 in a block process, CPU +1 %, every output identical; whole runs below | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Cheap worked-out tables kept only on the last layers used | `BNGE_LAYER_KEPT=12` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| A map column that is empty everywhere kept as one value | `BNGE_EMPTY_COLUMNS` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Lane parts of a road layer in number tables, in the shared file (needs our kernel) | `BNGE_LANE_ARRAYS` | this line and the next two together, recorded Chicago jobs: peak 29 MB less in a road process, 82 in a block process, CPU -1 to -2 %, every output identical; whole runs below | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Raw download pieces of roads dropped once the layer is made | `BNGE_CIP_DROP_ROADS` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Ground positions of the last block worked out again, not kept | `BNGE_GRID_AGAIN` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Which rows a map rule applies to, as one row of offsets instead of a small array per road | `BNGE_RULE_ROWS` | this line and the next seven together, recorded Chicago jobs: about 78 MB less Python data in a road process and 24 in a block process, plus 82 and 32 MB less numpy and native memory; CPU even, every output identical; whole runs below | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Row groups of tag files packed until a place in them is asked for | `BNGE_TAG_GROUPS` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| A list of road names nobody read, not made | `BNGE_GRADESEP_IDS` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Download pieces kept in memory, at most n MB | `BNGE_RANGE_MEM_MB=8` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Inputs of the last blocks' ground, last n kept | `BNGE_GEO_INPUTS_KEPT=12` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Larger worked-out tables kept on the last layers used, a number for each table | `BNGE_LAYER_KEPT_AT=name:n,...` | see above; with the last three tables 23 MB less in a road process | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| One copy of a text that many tables hold ("paved" was held 63,000 times) | `BNGE_SHARE_TEXTS` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Bus stop rows without fields nobody reads (needs our kernel) | `BNGE_BUS_ITEMS_LEAN` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Railway heights kept, at most n thousand points | `BNGE_RAIL_KEPT=800` | with the next line: 4 MB less in a block process, none in a road process | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Coordinates of height pieces kept, last n | `BNGE_CHUNK_GEO_KEPT=32` | see above | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Which row an id is on, looked up in the coded id column instead of a dictionary (needs `BNGE_TEXT_CODES`) | `BNGE_ID_ROWS` | recorded Chicago jobs: 22 MB less in a road process, 31 in a block process, CPU even, every output identical | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Bridge and tunnel ranges: one shared empty row, equal rows kept once | `BNGE_RANGE_ROWS` | recorded Chicago jobs: 24 MB less in a road process, 25 in a block process, CPU even, every output identical | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Graphics driver told to reserve small memory blocks for the main process's GPU device | `BNGE_GPU_LEAN` | the device's own memory 320 -> 97 MB (RTX 3080), same picture. In whole runs, with the longer table limits: peak ~6.1 -> 5.3 GB | whole run | [guide](server-data-guide.md#51-built-2026-12-25) |
| Road chain ends paired by sorting along x, not from a table of all pairs | `BNGE_CHAIN_SORTED` | recorded Chicago jobs: highest point of a road process 1,471 -> 1,326 MB, CPU even, every output identical | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Ground photo's roads painted in place; corners remember their own windows, not the whole photo | `BNGE_PAINT_LEAN` | recorded Chicago jobs: highest point of a block process 1,116 -> 1,079 MB, CPU even, same pixels | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Planned memory per process set by hand, for limits under 8 GB | `BNGE_WORK_MB=main:1000,block:750,road:600,far:350` | with the line below, whole cold Chicago at a 6 GB limit: peak 4,724 MB, mean 3,562, 621 core-s | whole run (1) | [guide](server-data-guide.md#51-built-2026-12-25) |
| Road processes not replaced every 40 jobs (limits of 6 GB and less); a setting that existed already | `BNGE_TASKS_PER_CHILD=0` | 731 -> 621 core-s at a 6 GB limit. The rule dates from when these processes grew to 1.6 GB; with our switches they peak near 0.8 | whole run (1) | [guide](server-data-guide.md#51-built-2026-12-25) |
| Rows of a road table in a list, not a dictionary | `BNGE_ROWS_LISTS` | recorded Chicago jobs: 9 MB less in a road process, 8 in a block process, CPU even, every output identical | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Speed sign rows of a map cell in a few arrays | `BNGE_SPEED_ROWS` | recorded Chicago jobs: 16 MB less Python data in a road process, none in a block process, CPU even, every output identical | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| A finished job's result let go at once, not at the next garbage collection | `BNGE_RESULT_FREE` | with the next line, whole runs: about 60 MB less on average, within the noise at the peak | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Worked-out plans kept in memory: at most 24 MB | `BNGE_MEM_CAP_MB=plans=24` | see above; a setting of our earlier limits | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Finished ground photos kept as the few pixels later steps read, the forest version as a difference | `BNGE_PHOTO_LEAN` | whole runs in the guide, with the next line | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Trees: distance grids in tiles, only where a road is, and let go after their last use | `BNGE_VEG_LEAN` | six recorded tree cells: 90-125 MB off the highest point of a cell, every output identical | isolated + whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Ground photo: road coverage only where a road is, forest copy as a difference, cliffs three rows at a time | `BNGE_COVER_LEAN` | recorded Chicago jobs: highest point 21-64 MB lower, CPU even, same pixels | isolated + whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Ground photo: pixel positions worked out 128 rows at a time | `BNGE_GRID_STRIPS` | a block photo's own working memory 170 -> 121 MB in one recorded job, CPU even, same pixels; no gain seen in two whole runs | whole run | [guide](server-data-guide.md#51-built-2026-12-25) |
| Season colours two rows at a time; a road segment's bins as runs | `BNGE_KERNEL_LEAN` | season step 9 % less CPU (126 -> 115 ms at 2048 pixels), a road process' highest point 1,480 -> 1,448 MB, same bytes | isolated | [guide](server-data-guide.md#51-built-2026-12-25) |
| Main process waits for a worker's road plans instead of making them itself after 120 s | `BNGE_PLAN_PATIENT` | in Tokyo that held both ground workers up for over 3 minutes, once; no wait that long in the runs since, so its gain isn't measured | tests only | [recordings](recordings-2026-12-25.md) |
| Idle workers over n MB replaced by fresh ones after a teleport | `BNGE_FRESH_MB=800` | eight cities in one session: server mean 6.0 -> 4.8 GB, peak 7.6 -> 6.7 GB, no more CPU; ground times within ~8 s | tour (1 each) | [recordings](recordings-2026-12-25.md#what-it-shows) |
| Plans and bridge profiles of places left behind (over ~60 km away, a minute unused) let go | `BNGE_LEFT_REGIONS=2` | eight-city tour: block workers 1,123 / 1,436 -> 932 / 1,133 MB at the end | tour (1 each) | [recordings](recordings-2026-12-25.md#what-it-shows) |
| Table of where trees keep their leaves mapped from a file | `BNGE_LEAF_MAPPED` | the main process held 52 MB of it; with the next two lines, whole runs in the guide | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Snow ground of a map cell dropped once the snow is made (needs `BNGE_SNOW_GROUND`) | `BNGE_SNOW_DROP` | the main process held 35 MB | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Main process reads the runways from the workers' shared file (needs `BNGE_SHARED_TABLES`) | `BNGE_AIRPORTS_MAPPED` | the main process held ~29 MB with the airports | whole run, together | [guide](server-data-guide.md#51-built-2026-12-25) |
| Elevation tiles shared by all workers | `BNGE_SHARED_DEM` | ~50-150 MB (estimate) | isolated | [09](server-ram-09-shared-store.md) |
| Finished road layers shared by all workers | `BNGE_SHARED_LAYERS` | ~200-350 MB private memory (estimate) | isolated | [09](server-ram-09-shared-store.md) |
| Remembered answers counted in the map cache's limit | `BNGE_MAP_COUNT_MEMOS` | none, +6 % CPU | no gain | [01](server-ram-01-what-fills-it.md) |
| That counting held to 0.5 % of the time | `BNGE_MAP_COUNT_LEAN` | counting took ~50 of ~1,190 CPU-s in a profiled 8 GB drive | built | this line |
| Station rows kept for the last 6 map layers only | `BNGE_BUS_ITEMS_KEPT=6` | 44 -> 7 MB held in a road process, but +2 s CPU in 60 jobs and the same peak | no gain | this line |
| Shared arrays not counted in the map cache's limit | `BNGE_MAP_MAPPED_FREE` | not measured alone | built | [07](server-ram-07-sharing-road-layers.md) |
| Freed blocks returned at once / trim more often | `BNGE_MMAP_KB`, `BNGE_TRIM_S` | `BNGE_MMAP_KB=256`, recorded Chicago jobs, one run: peak 1,279 -> 1,147 MB (road process) and 923 -> 848 (block), for ~6 % more CPU | isolated | [06](server-ram-06-bounds.md) |

## Server: roads

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Split road layers kept on disk like the others | `BNGE_ROADS_SPLIT_KEPT` | part of the best setups | drive (3, together) | [07](server-ram-07-sharing-road-layers.md) |
| Only bus stations read from the places layer | `BNGE_PLACES_BUS` | part of the best setups | drive (3, together) | [07](server-ram-07-sharing-road-layers.md) |
| Road specs kept when lidar is missing | `BNGE_SPECS_KEEP_RULE` | flight route -13 % CPU; car route none | drive (3) | [flight-perf-01](flight-perf-01-specs-on-ruled-layers.md) |
| Road surface found again without weather | `BNGE_SKIN_KEY_SHOWN` | return visit without weather: road CPU 166 -> 46 s | drive (1) | [08](server-ram-08-warm-session.md) |
| Road pieces before the traffic graph and signs | `BNGE_ROADS_AHEAD=nav,signs` | 8 GB setup: longest wait for the river bridge 41-44 -> 23-30 s, CPU 1,706 -> 1,590-1,614 core-s; the car still had to be set back | drive (2) | this line |
| Neighbour cells' answers kept | `BNGE_NEAR_KEPT` | none | no gain (2) | [07](server-ram-07-sharing-road-layers.md) |
| Traffic graph's bridge and tunnel solves kept on disk | | not known | design | [08](server-ram-08-warm-session.md) |
| Road surfaces not rebuilt while the weather is missing | `BNGE_SKIN_STATE_HOLD` | 128 identical rebuilds, 42 of 1,675 core-s in one drive without weather | built | [cpu-03](server-cpu-03-shared-work.md) |
| A road layer made by one process for all | `BNGE_ROADS_ONCE` | three processes at once, with the two below: 8-12 -> 3.5-3.9 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Neighbours' lane ends shared | `BNGE_LANE_JOINTS` | 56-61 -> 31-36 ms a cell in later processes | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Motorway lanes from the motorways' rows alone | `BNGE_LANE_ROWS` | 56-61 -> 41-50 ms a cell | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Teleport solves only the tunnels at the spot | `BNGE_TUNNEL_SPOT` | 11.7 s CPU -> 15 ms a teleport beside tunnels | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Only stations in a road tile's reach laid out | `BNGE_STATION_REACH` | 14.7 -> 4.4 CPU-s for 50 tiles | isolated | [cpu-01](server-cpu-01-roads.md) |
| Far decks and other tiles' exit signs skipped by their boxes | `BNGE_SIGN_BOXES` | 17.7 -> 5.7 CPU-s for 28 sign tiles | isolated | [cpu-01](server-cpu-01-roads.md) |
| Small bridge, tunnel, plan and sign loops in Rust (needs rebuilt kernels) | `BNGE_NATIVE_MATHS` | 1.5-58 times quicker per call | isolated | [cpu-01](server-cpu-01-roads.md) |
| Bridge lifts made once for both ends | `BNGE_END_PAIRS` | 3.9 -> 2.5 s per traffic graph | isolated | [cpu-01](server-cpu-01-roads.md) |
| Bridge and tunnel chains solved once in a run, shared by all processes | `BNGE_CHAIN_SHARE` | 304 -> 296 CPU-s with processes run one after another; 11.7 of 45.7 CPU-s of solves were repeats | isolated | [cpu-01](server-cpu-01-roads.md) |
| A tunnel chain's ground roads packed once | `BNGE_TUNNEL_LINES` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| Bridge parts paired by their boxes | `BNGE_DECK_GEOM` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| Fence, barrier, shelter and road rows found once per layer | `BNGE_TAG_ROWS` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| A tile's props from the map features near it | `BNGE_PROPS_NEAR` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| No ramp layouts where no highway reaches | `BNGE_RAMPS_NEAR` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| Signal spots: ground asked once | `BNGE_SIGNAL_SPOTS` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| State line edges cut to the cell once | `BNGE_BOARD_EDGES` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| Height limits asked by box | `BNGE_LIMIT_BOXES` | together, below | isolated | [cpu-01](server-cpu-01-roads.md) |
| **All 13 together** |  | a drive's recorded road jobs 362 -> 227 CPU-s, ground planning 95-108 -> 69, same files | isolated | [cpu-01](server-cpu-01-roads.md) |

## Server: terrain, photos, elevation

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Plans wait up to 30 s for lidar, first ground does not | `BNGE_LIDAR_PLAN_WAIT=30` | 9,482 -> 765 core-s on a cold start; Manhattan's first ground 45 -> 7 s | drive (3) | [flight-perf-05](flight-perf-05-lidar-plan-wait.md) |
| Road planning for a place a teleport left stops between two roads, not only between two map cells; the cells the server asks a worker for, the traffic graph and far tiles too | `BNGE_PLAN_LEAVE` | Innsbruck after Tokyo ready in 8, 19 and 14 s, 88 s before (1 run) | game (3) | [big test](big-test-chicago.md) |
| First ground after a teleport from the cells under it alone | `BNGE_L0_OWN_CELLS` | first visit to Chicago: stand-in ground ready in 13.0 / 11.8 -> 7.0 / 6.4 s; 4.1 -> 1.7 CPU-s with the map on disk, same files | drive (2, replay of the first 75 s) | this line |
| Runway smoother's matrix made once per shape | `BNGE_RUNWAY_DTD_MEMO` | far tiles -6 % CPU | drive (3) | [flight-perf-02](flight-perf-02-runway-dtd-memo.md) |
| Same matrix written from its diagonals | `BNGE_RUNWAY_DTD_BAND` | airport start: first ground 18.3 -> 16.7 s | drive (3) | [flight-perf-08](flight-perf-08-runway-dtd-band.md) |
| Tunnels under a ground question found by their boxes | `BNGE_COVER_BOXES` | 1 km block's ground 956-1,148 -> 114-121 ms (downtown) | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Lakes and rivers worked on in windows | `BNGE_SEA_WINDOWS` | 96 cells 10 -> 5 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| A water raster built by one process for all | `BNGE_SEA_ONCE` | four processes at once, with the line above: 31-34 -> 9 s | isolated | [cpu-03](server-cpu-03-shared-work.md) |
| Rivers' distance to roads kept per cell | `BNGE_RIVER_CLEAR` | 543-582 -> 72-82 ms per set-up | isolated | [cpu-03](server-cpu-03-shared-work.md) |

## Server: work saved between sessions

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Ground heights that do not depend on which block asked | `BNGE_CHUNK_CELLS` | fixes steps of up to 5 cm; needed by the next line | drive (1), 28 of 28 blocks identical | [05](server-ram-05-block-keys.md) |
| Saved ground found again after a restart | `BNGE_BLOCK_KEY_STABLE`, `BNGE_BLOCK_PADS_PAINTED` | second return visit 669 -> 602 core-s, first graded ground 33 -> 6 s | drive (1) | [05](server-ram-05-block-keys.md) |
| Weekly map build taken once a month | `BNGE_PIN_HOLD_DAYS=30` | first return visit 1,152 -> 1,039 core-s | drive (1) | [05](server-ram-05-block-keys.md) |

## Server: ground, photos, far tiles, railways

Test inputs and what is not covered: the table in [cpu-02](server-cpu-02-ground.md). None has been through a whole drive.

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Far workers share ground squares instead of each rendering them | `BNGE_FAR_SQ_ONCE` | 4 workers: 1.91 -> 0.62 CPU-s a square; ~58 CPU-s a drive (estimate) | isolated | [cpu-02](server-cpu-02-ground.md) |
| Ground and photo kernels in quicker forms (needs rebuilt kernels) | `BNGE_FAST_KERNELS=1` | block photo 1.97 -> 1.38 CPU-s | isolated | [cpu-02](server-cpu-02-ground.md) |
| Block pictures through a quicker PNG encoder (needs rebuilt kernels) | `BNGE_FAST_PNG` | height map 21.9 -> 4.7 ms, a third smaller; game reading them not tested | isolated | [cpu-02](server-cpu-02-ground.md) |
| Bridge heights that rails ask for kept | `BNGE_RAIL_BRIDGE_MEMO` | 205 windows 5.2 -> 1.55 CPU-s, with `BNGE_RAIL_LIMIT_VEC` | isolated | [cpu-02](server-cpu-02-ground.md) |
| Short track window made once per build | `BNGE_RAIL_SHORT_JOB` | gain not measured | built | [cpu-02](server-cpu-02-ground.md) |
| Lots and building rings worked out once per layer | `BNGE_LOTS_AT_ONCE` | part of the photo gain | isolated | [cpu-02](server-cpu-02-ground.md) |
| What a map layer draws in the ground kept | `BNGE_GROUND_LAYER_MEMO` | part of the photo gain | isolated | [cpu-02](server-cpu-02-ground.md) |
| Ramp gores look only at nearby carriageways | `BNGE_GORES_NEAR` | 0.85 -> 0.11 CPU-s for four squares | isolated | [cpu-02](server-cpu-02-ground.md) |
| One process builds a tree cell | `BNGE_VEG_ONCE` | gain not measured | built | [cpu-02](server-cpu-02-ground.md) |
| Foreign photo services not asked far inside another country | `BNGE_PHOTO_ABROAD_SKIP` | Chicago: 120 s of timed-out waiting avoided (estimate); can change photos near borders | built | [cpu-02](server-cpu-02-ground.md) |

## Server: main process

The main process uses ~109 CPU-s of the replayed drive, not the ~233 its profile seemed to show (waiting was counted too). Together
the five lines save an estimated 13-14 of them.

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Photo tiles fetched ahead stored, not unpacked | `BNGE_PHOTO_FETCH_RAW` | 714 far textures: 1.5-1.9 -> 0.3 CPU-s | isolated | [cpu-04](server-cpu-04-main-process.md) |
| Snow map's ground made and stored with less work (one part needs rebuilt kernels) | `BNGE_SNOW_GROUND` | first visit: 945 cells 1.8 -> 0.75 CPU-s; later 0.6 -> 0.03 | isolated | [cpu-04](server-cpu-04-main-process.md) |
| Street name from the streets near the car | `BNGE_STREET_BOXES` | ~100 -> 0.6 ms a question | isolated | [cpu-04](server-cpu-04-main-process.md) |
| Photo shadows use the grid already made | `BNGE_SHADE_GRID` | ~0.4 s less for each photo made while the map loads | isolated | [cpu-04](server-cpu-04-main-process.md) |
| Road widths for tree cells kept per layer | `BNGE_VEG_HALVES` | 6 cells 2.2 -> 1.95 CPU-s | isolated | [cpu-04](server-cpu-04-main-process.md) |

## In the game (mod)

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| New ground photo bound once, not per layer | `terrain.ONE_REBIND` | 77 -> 8 ms per photo | drive (3) | [flight-perf-06](flight-perf-06-one-photo-rebind.md) |
| Water checked against near tunnels only | `waterguard.NEAR_ONLY` | with the line above: frames over 50 ms 13.0 -> 5.9 a minute | drive (3) | [flight-perf-07](flight-perf-07-water-near-bores.md) |
| Unchanged road surfaces left alone | `roads.KEEP_SAME_SKIN` | 25 % fewer rebuilds, no smoother | no gain | [game-smooth-03](game-smooth-03-memory-setup-in-game.md) |
| Bridge collision asked for earlier | `roads.AHEAD_LEAD_S` | none proven | no gain | [game-smooth-02](game-smooth-02-bridge-and-resends.md) |
| Terrain refresh held while driving | `refreshhold.ON` | held 0-1 times | no gain | [game-smooth-01](game-smooth-01-whats-left.md) |
| Solid trees and furniture stay solid behind the car | `trees.KEEP_SOLID` | items made -18 to -24 % on a route | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Resent tile: only changed trees and furniture made again; fixes missing and doubled items | `trees.MATCH_RESEND` | nothing made for an identical resend | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Deadline for items made solid far ahead (a safety fix, needed when rebuilds get rarer) | `trees.LATE_POINTS` | none; may add rebuilds | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| No garbage when choosing each tree's shape | `trees.LEAN_ITEMS` | 404 -> 0 bytes, 356 -> ~80 ns an item | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Tiles looked at again only for distances that matter to them | `trees.BAND_OWN` | rows looked at -66 %, time within noise | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Collider check reads the car once | `roads.CAR_ONCE` | engine calls 53 -> 1.4 a frame | isolated | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Road tiles keep only what is needed later | `roads.TRIM_DATA` | memory not measured | built | [mod-cpu-01](mod-cpu-01-frame-work.md) |
| Longer wait between rebuilds while driving | `roads.ROLL_DEFER_S` = 60-90 | rebuilds halved in the bench, but the car reaches items that are not solid | worse | [mod-cpu-01](mod-cpu-01-frame-work.md) |

**One change has no switch:** the server's road surface message carries a digest of its content, which `KEEP_SAME_SKIN` reads.

**Tried, not worth a setting:** lower data resolution (elevation, ground grid): -3 % CPU, no memory. [server-ram-10](server-ram-10-data-resolution.md)

## Cost by feature: what a player could switch off

For players who would trade quality for speed. CPU of one traced first-visit drive (cold downtown Chicago in the game, 1 run, 8 GB
setup), so rough. Switches: the server's options (`server/earthargs.py`) and the mod's settings (`settings.lua`), both checked.

| Feature | CPU | Own switch today | What is lost |
|---|---|---|---|
| Traffic road graph | was 160 s; now ~2.5 % of a drive with our switches, so no toggle | `--traffic` | AI traffic, GPS, the mini-map's roads |
| Signs (all kinds together) | 86 s | in the game's settings: highway, direction, town and road signs | Signs |
| Trees | at least 18 s | `--trees` (server); amount and distance in the menu | Trees |
| Railways | 8 % of a drive and ~0.5 GB (725 -> 668 core-s, 7.2 -> 6.7 GB, 1 run) | **new:** `BNE_RAILWAYS=off`, in the menu as Experimental > No railways (needs a server restart) | Tracks, stations, crossings, and the ground shaped for them |
| Distant scenery | about 210 s | `--far-radius` (distance) | View distance |
| Buildings | 13 % of a drive (725 -> 631 core-s, 1 run) | `BNE_BUILDINGS=off`, in the menu as Experimental > No buildings (needs a server restart) | All buildings |

Other options that exist: `--roads`, `--sidewalks`, `--airports`, `--sea`, `--gas-stations`, `--grading`, `--surface`.

**Plan (points 1 and 2 are built for railways and buildings; 4 is not):**

1. Make a feature cheaper first; that helps everyone. A toggle is for what still costs a lot after that.
2. Off means the work is not done, not only hidden. Railways also shape the ground and bridges, so the setting must be in the cache keys:
   saved ground is kept apart for on and off.
3. No presets of our own: the game's settings page has five quality presets already (Low to Extreme). Whether Low should also leave out
   railways is for the project to decide. Defaults stay as they are.
4. The measured cost shown beside each toggle.

To measure: each feature off against on, CPU, RAM and frame time, first visit and return visit.

## Diagnostics (change nothing)

`BNGE_CACHE_LOG_S`, `BNGE_MAP_STATS`, `BNGE_KEY_WHY`, `BNGE_NAV_STATS`, `BNGE_BLOCK_VERIFY`, `BNGE_JOB_CPU`, `BNGE_JOB_CAPTURE` (with
`tools/jobbench.py`: real worker jobs and single functions recorded once, run again alone, output compared).

## Tests that fail with a switch on, as expected

- `BNGE_FAST_PNG`: `test_surface` compares file bytes; the pixels are the same.
- `BNGE_VEG_ONCE`: three tests of `test_vegetation` start a second reader within 60 s of a failed download; it now takes the first one's
  unfinished tree cell for the rest of those 60 s, as one process always did for itself.
- `BNGE_SEA_ONCE`: `test_seacarve` counts map reads.
- `BNGE_LIDAR_PLAN_WAIT`: `test_latework` and two tests of `test_lidarz` expect planning not to wait for the lidar; waiting is the switch.
- `BNGE_L0_OWN_CELLS`: `test_lidar_plan_wait` expects the lidar to be asked for a stand-in block; it no longer is.
- `BNGE_SHARED_LAYERS`: `test_cache_pruning_attack` (h13), `test_mapped_free` and `test_roadlayercache` look for the old file, or the old limit
  on mapped layers. Damaged shared files are covered by `test_shared_layers`.
- `BNGE_MAP_RELEASE`: one test of `test_mapdata` keeps a plain number where a layer belongs.
- `BNGE_TRIM_JOB_S`, `BNGE_ROADS_AHEAD`, `BNGE_RUNWAY_DTD_BAND`, `BNGE_FAST_PNG`: `test_cache_caps`, `test_smallorder`,
  `test_runwaygeom_memory` and `test_terrain_files` each check the old path with the switch off, or stub it.

Full server suite, 726 modules, 2026-12-24: off, 3 not OK; on, 21. Two of the 3 were slips of this fork (`np.hypot` in `stationreach.py`, the
shared far squares missing from the airport register), fixed; the third needs the `fontTools` package, not installed here. The others are the
ones above, or stand-ins since fixed. The touched modules were run again, not the whole suite.

## Not covered by any test yet

- A whole-server suite run with everything together, other cities than Chicago with these switches, Windows, 16 threads, long drives.
- "Together" above means the switch was only measured in a set, never alone.

## Ideas with a known size, not built

- Merged road plans take ~8 MB each, not the ~1 MB the code expects: 95-99 % of the rows of two of their columns (a third of the bytes) are
  empty. Stored sparse (a change in the Rust kernels) more would fit in the cache; two thirds of the merges in 25 replayed road jobs were
  repeats (75 against 23 with a large cache). Worth about 0.5-1 % of the CPU.
- Each worker hashes the server's code at its start (~1 s each). Only when run from source: the packaged app carries the answer.
