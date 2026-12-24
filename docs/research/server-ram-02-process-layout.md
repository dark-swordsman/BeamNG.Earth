# Server memory 02: processes, caches, and a layout that fits in 8 GB

Date: 2026-12-23. Code read on `perf/flight-investigation` (67159cac7). Nothing was run for this document.

Labels used below:

- **MEASURED**: a number from an earlier run in this folder's documents (method there), or from a comment in the code
  ("measured upstream": their number, not checked by us).
- **CODE-READ**: what the code says, with file and line. Shapes and types give entry sizes.
- **ESTIMATED**: my arithmetic, shown. An estimate is not a result.

**Corrected the same evening, after the first real measurement** (Auto, one snapshot, 11 processes, 16,390 MiB of
private and swapped memory):

- A fresh worker holds **~108 MiB**, not upstream's 0.4-0.5 GB. Eleven idle processes are ~1-1.5 GB, not 6-7. A process
  costs what its own caches and working memory grow to, so fewer processes still help, but because there are fewer
  copies of the caches. Bounding the caches does the same job without removing a process.
- Merged plan sets are **8-10 MB each, not ~1 MB**: 1,300 MiB in all. Idea 6 below was ranked too low.
- At setting 8 each shed request left **0.8-4.2 GB** with nobody asked, not ~10 GB (that is the rule's worst case, every
  process just under the line). Caches were full again within a minute, which explains the overshoot better.

What was built from this: `server-ram-06-bounds.md`. The text below is as first written, but for the marked lines.

Units: our capture tool reports MiB, and our documents call 1000 MiB "1 GB". The setting `--max-ram-gb 8` is 8192 MiB.
Tables here are in MiB unless they say otherwise.

## In short

1. **The peak does not follow the setting.** MEASURED on a cold downtown Chicago car drive (8 threads, 31 GB): Auto
   ~18 GB, setting 8 gives 13.7 GB, setting 6 gives 8.1 GB.
2. **At setting 8 the server still starts its large layout**: 11 processes on that PC, 15 on a 16-thread PC (22 with
   the burst). *(Corrected: a fresh worker is ~108 MiB, so this is not 6-7 GB before any work; each process then fills
   its own caches.)*
3. **The setting is a target for a watchdog, not a limit on work.** Nothing asks "is there room for this job?" before
   a job starts. The watchdog's request to drop caches skips every process that is under 1.25 times its equal share,
   so by its own rule the server can, at worst, sit at 1.25 x 8192 = 10,240 MiB with nobody asked to drop anything
   *(MEASURED later: 0.8-4.2 GB was left untouched per request)*.
4. **The biggest step is the layout**: one process for all blocks, two road processes, one far process, plus main.
   Setting 6 already uses it and peaks 5.6 GB lower. But setting 6 also lowers the picture (no de-shadow, no colour
   match, fewer far tiles). The two must be separated so 8 GB can keep the full picture.
5. A layout alone does not make a hard limit. That needs **admission**: main reserves memory for a job before it
   sends it. This is the part that does not exist today in any form.

## 1. Processes

### How they start (CODE-READ)

- All pools use the `spawn` start method on Linux and Windows (earthd.py:14199). A worker starts as a new Python, so
  it shares no Python or numpy memory with main. There is no fork or forkserver.
- Fork would be unsafe: main has more than 20 thread pools and many threads when workers start.
- Each worker runs `blockworker.init` (the late pool: `init_late`) and builds its own `_State` (blockworker.py:139):
  its own downloader, elevation reader, airport list, map data reader, sea carver, surface maps, road plan store.
- Pools are `ProcessPoolExecutor`s wrapped to respawn after a crash or a hang (pools.py:797). A worker runs one job at
  a time (pools.py:293), but a road job plans up to 4 cells at once in threads (grading.py:145).
- When run from source, `spawn` makes every worker import `earthd` again as `__mp_main__`: 225 modules and 183,000
  lines, against 104 modules and 104,000 lines for `blockworker` alone (static count of top-level imports). The
  packaged app starts from the launcher, so it may not pay this. **How many MB that costs is not known.**

### What each one does

| Process | Jobs | Why it is separate |
|---|---|---|
| Main | Game connection, scheduling, photos, de-shadow, colour match, far textures, sea, trees; many thread pools | Owns the connection; must not stall |
| Block (request) | Ground blocks the game waits for | GIL: a block took 3-10 times longer beside other Python work (comment in blockworker.py) |
| Block (prefetch) | Blocks ahead of the car | So prefetch never delays a request |
| Photo | Base photo of a block | Same; only from 12 threads |
| Far | Far terrain tiles | GIL, parallel work |
| Road | Road tile meshes, plans | GIL: road Python was ~80 % of main's busy thread time (blockworker.py:1581) |
| Far building | Far buildings | Keeps road workers free |
| Late | Slow plan decisions (`latework.py`) | Its own run, away from the player's queue |

Three further reasons hold for all of them: a crash loses one job and not the server, a hung job can be killed, and
replacing a process is the only sure way to give its memory back.

### How many (CODE-READ, earthd.py 758-800, 14125-14420, 14826-14895)

| | Emergency / lean | Small (setting 6) | Desktop, 8 threads / 31 GB (setting 8) | Desktop, 16 threads / 62 GB |
|---|---|---|---|---|
| Main | 1 | 1 | 1 | 1 |
| Block | in main | 1 (both lanes) | 2 | 1 + 2 |
| Photo | - | - | - | 1 |
| Far | in main | 1 | 3 (+1 burst) | 3 (+7 burst) |
| Road | 1 | 2 | 3 | 4 |
| Far building | in road | in road | 1 | 1 |
| Late | - | - | 1 | 2 |
| **Total** | **2** | **5** | **11 (12)** | **15 (22)** |

The counts are for an unlimited setting where they depend on it; the limit also caps road and far burst (section 4).
Linux adds one tiny resource-tracker process.

The tier comes from the limit alone: under 3147 MiB lean, under 6294 MiB small, otherwise desktop. So 6 GB is small
and 8 GB is desktop. There is nothing in between, although the desktop layout needs far more than 8 GB.

## 2. What is held in memory

Every row exists **once per process that uses it**, unless "main only" is given. "Dropped" means it is dropped when the
watchdog asks for a shed. Sizes per entry are CODE-READ from shapes and types; totals are ESTIMATED upper bounds.

### Larger ones

| Cache | Entry | Bound | Full size, each process | Dropped? | Count right? |
|---|---|---|---|---|---|
| Elevation tiles (`dem.py` `_lru`, PACKED_MEM_TILES dem.py:106) | 512 x 512 float32 = 1 MiB | 256 tiles (small 192, lean 64) | 256 | yes | yes |
| Recent raw elevation (`_raw12_kept`) | ~1 MiB | 16 | 16 | **no** | yes |
| Map data layers (`mapdata.py`) | one cell and layer | 384 MB by estimate | mostly shared file pages | yes | **no, see below** |
| Road plans (`grading.PlanStore`, grading.py:8377) | ~30 km region with all its cells | 6 regions | **no byte bound** | **no** | **not counted** |
| Planner ground cache (`enu_cache`) | 0.02-0.5 MB | 512 cells per planner | up to 256 per planner | **no** | count only |
| Chain stores (roads.py:11916) | region | 12 per purpose, dicts inside unbounded | unknown | **no** | **not counted** |
| Road facts (roads.py:1012) | ~0.6 MB per city cell of 8 entries | 640 entries | ~48 | workers only | count only |
| Road system memos (`roadsys`) | mixed | by count | ~230 (measured upstream, dense city) | workers only | count only |
| Placement contexts (roads.py:4008) | pins its map layers | 16 | ~190 (measured upstream) | workers only | **pins not counted** |
| Road corners (roadcorners.py:28) | pins its map layers | 16 | 645 in main (measured upstream) | yes | **pins not counted** |
| Height chunks (heightmap.py:146) | 128 x 128 float64 = 128 KB, geo 256 KB | 512 + 128 per anchor, 2 anchors | 192 in block workers | workers only | yes |
| Photos (`imagery.py`) | 256 x 256 x 3 = 192 KB | 512 raw, 384 decoded, 160 MB of JPEG | ~335 per object; **main has two: ~670** | **not in main** | yes |
| Rail and lane tag shards (`railtags`) | ~20 MB per shard | **none** | unbounded | yes | **not counted** |

### Smaller ones

| Cache | Bound | Full size | Dropped? |
|---|---|---|---|
| Vector tile bytes (`pmtiles`) | 96 MB | 96 | no |
| Range reads (`rangeread`) | 64 MB | 64 | yes |
| Simplified shapes (`overture`) | 64 MB | 64 | not seen |
| Raw lidar for roads (`roadz`) | 48 MB, plus 96 + 192 entries, one small unbounded dict | 48+ | not seen |
| Rail nodes and joins (`railprofile`) | 3,000,000 x 16 B, 32 MB | 80 | yes |
| Batter memo (grading.py:9058) | 196,608 segments | ~30 | yes |
| Sea rasters (`seacarve`) | 48 of up to 1026² x 9 B | mostly mapped; worst 450 | not seen in main |
| De-shadow, main only | 512 tiles x 192 KB, 16 regions x 3.4 MB | 96 + 57 | no |
| Horizon blocks, main only | 1024 x 16 KB | 16 | no |
| Airports | all | ~31 main, less in workers | no |

### Three counting problems

1. **Map data is counted wrong in both directions.** `_nbytes` (mapdata.py:400) takes array size x 1.5. Large arrays
   are read-only views of a mapped file: all processes share those pages and the system can drop them, so they are
   over-counted. What the code later attaches to a layer (local coordinates at 16 bytes a point in two frames, earth
   coordinates at 24 bytes) is private and not counted: up to 56 private bytes a point against 32 mapped ones.
2. **Dropping the map data does not free what others hold.** Placements, road corners, paint sets and planners keep
   references to the same layers.
3. **DuckDB has no memory limit.** The connection sets only threads and extension options (overture.py:940). DuckDB's
   default limit is 80 % of the PC's RAM. How much it really uses during a download is not measured.

## 3. How data crosses processes (CODE-READ)

| Path | What | Size |
|---|---|---|
| Pickle through a pipe | Job arguments; results are mostly file names and small records | KB |
| | Far tile result | ~470 KB |
| | Base photo, 2048 x 2048 x 3 | 12.6 MB, about 4 copies on the way: ~50 MB for a moment |
| Files | Plans, facts, blocks, meshes, textures | Read again by each process |
| Mapped files | Map data mirror, sea, walls, gravity, static maps | Shared, clean pages |
| Shared memory | Only the budget table and the network counters | KB |

So copying between processes does not cause the gigabytes. **Holding the same decoded data in 5 to 11 processes
does.** Elevation tiles are the clear case: they used to be mapped `.npy` files that all processes shared. Since the
on-disk form is packed, each process unpacks its own copy. That change saved 1.1-3.1 GB of disk writes (upstream's
comment), so going back has a price.

## 4. Why 8 GB is passed

### The sizing spends the same memory twice (CODE-READ, `budget.ram_desktop_sizes`)

At 8192 MiB:

- road processes = (8192 - 3072) / 1229 = 4
- far processes = (8192 - 4096) / 820 = 4

Both formulas take the same free memory. Together: 3072 + 4 x 1229 + 4 x 820 = **11,268 MiB** by the code's own
allowances. On the 8-thread PC (3 road, 4 far) it is **10,039**. Far building, late and photo processes are in neither
formula. The far pool's base of 3 is not lowered by it either.

### The watchdog reacts late, and accepts too much (CODE-READ, memwatch.py)

| Step | Rule | Effect |
|---|---|---|
| Look | every 5 s | |
| Ask for a shed | from 90 % of the limit, at most every 60 s | Only processes over 1.25 x limit / count (memwatch.py:46). With 11: 931 MiB. **11 x 931 = 10,240 MiB can stay** |
| Do the shed | when the worker's present job ends | Nothing happens during a job, which is when the spike is |
| What a shed gives | caches only | Upstream's note: 0.3-0.6 of 1-2.4 GB. The process floor stays |
| Hold work back | after 2 looks over the limit | Only far tiles and far buildings, and only down to 1 job each. **Blocks, roads, photos and late jobs are never held** |
| Relax | after 180 s | Half the far processes again, even if still over |
| Replace a process | over for 20 s, 60 s between, not if its queue is long | Old and new exist together until the job ends |

Also:

- The **late pool is never registered** with the watchdog (the `register` list after `server.photo_pool = photo_pool`
  in earthd.py leaves it out). Its memory counts in the total, but it is never replaced.
- **Main drops only four caches**: elevation, map data, range reads, road corners (earthd.py, `register_shed` calls).
  Its photos, plans, facts and memos stay.
- Each worker's own ceiling is 1662 MiB at this setting. Ten workers: 16.6 GB.

### Does admission account for job spikes?

**No.** Three things come close and none does it. The far gate counts jobs, not bytes. The burst check asks for room
for the biggest process (at least 1400 MiB), but only for extra far processes. The process counts use one average
allowance per type. No job kind has a known peak, and no job waits because memory is short.

### Does the arithmetic explain 13.7 GB?

*(Corrected: the measured sheds do not support the 10.2 GB below; caches refilling within a minute do more.)*
ESTIMATED: 10.2 GB that the shed rule tolerates, plus growth while the watchdog waits. Up to ~65 s can pass before a
shed is even asked for, then the job must end. MEASURED growth on a flight was ~2 GB a minute, so 2-3 GB more. That
gives 12-13 GB, near 13.7. This is a consistent story, not proof; a log of sheds, gates and replacements against the
memory curve would prove it.

A cross-check from one MEASURED snapshot (different run): 3 road at ~1.45, 4 far at ~1.14, 2 block at ~1.6, main 2.6,
far building 0.95 = 15.7 GB. Every type is over its allowance.

For setting 6: 4 workers x 1400 ceiling + main 2-3 GB = 7.6-8.6 GB (ESTIMATED), against 8.1 MEASURED. So **the peak
follows process count x ceiling + main**, not the setting.

## 5. Design options

| Option | Linux | Windows | Exact output | Verdict |
|---|---|---|---|---|
| Fewer processes | works | works | yes, if detail settings stay | **First.** *(Corrected: ~0.1 GB before its caches; the gain is the caches it no longer fills)* |
| Admission by memory | works | works | yes: only order and time change | **Needed for any real limit** |
| Smaller private elevation cache | works | works | yes | **Cheap.** A miss costs ~0.5-0.7 ms (upstream) as the packed file is in the system's file cache |
| Elevation in shared memory | needs `/dev/shm`; small in containers, so a fallback is needed | works: a named section, counted as committed at once, gone when the last handle closes. **Not in private bytes**, so the budget must add it | yes | Later, only if misses cost too much |
| Elevation as mapped plain files | works, `BNGE_DEM_MIRROR_ZSTD=0` | works, but a mapped file cannot simply be deleted or replaced | yes | Fallback. 1.1-3.1 GB more disk writes |
| Share map data and plans | large arrays already shared | same | yes | The rest is Python objects; cannot be shared without a new format. No |
| Threads instead of processes | see below | same | must be proven | Only for photos, textures and decoding |
| Fork after loading | saves some at first; reference counts dirty the pages | **does not exist** | yes | No. Most players use Windows |
| Heights as float32 instead of float64 | - | - | **no**: changes heights in the last bits, so plans and meshes too. Not visible, but it breaks the bit-identical rule | No |
| Drop values that can be recomputed (chunk geo, second-frame coordinates) | works | works | yes | Good small step; costs CPU |
| Replace workers after N jobs | works; `malloc_trim` helps in between | works, and matters more: upstream MEASURED that compacting the heap gave almost nothing back (12.65 to 12.60 GB, comment at budget.py:1190) | yes | Yes, but the old one must go before the new one starts |
| Limit by the system (cgroup, Job Object) | works | works | a job can fail | Safety net at most. It turns "too much" into a crash |

### Do the Rust kernels allow threads?

CODE-READ, by a text search of each function's own body: about **410 of ~1,150** exported functions release the GIL.
(A helper called from a function may release it too, so this is a lower count.)

- Release it: elevation decode, far textures, texture compression, photo warping, land cover, vector tile decode,
  colour match, de-shadow, mesh packing.
- Hold it: most road, bridge, tunnel, rail, building and tree logic, and `build_block`, which calls back into Python.

The kernel module is also marked as needing the GIL and built for the stable ABI, so free-threaded Python is not open
to it today. Upstream's own comparison (comment at LEAN_PROCS) shows what threads cost for this work: with one process, 10 of 17
blocks were late, and only a quarter of the road tiles were made. **So blocks and roads stay in processes.**

## 6. Target: five processes, memory reserved before work

- **Main**, **1 block**, **2 road** (they also make far buildings), **1 far**.
- The photo job goes to the block process, as setting 6 does. Late jobs run in a road process when it is idle.
- Detail settings stay at desktop: the layout no longer decides the picture.
- Main keeps a **ledger**. A job starts only if: memory in use + reserves of running jobs not used yet + this job's
  reserve <= limit. Reserves are learned per job kind (a high percentile of past growth) with a safe first value.
- Order when memory is short: requested block, road near the car, prefetch block, road ahead, far, far building, late.
  One job may always run, so the server can never lock up.
- Before it holds a job, main asks idle workers to drop caches, whatever their share is.
- More RAM is **lent by need**: a second far or third road process starts only if the ledger has room for its floor
  and one job, and goes after 60 s idle. The far pool already works this way (ElasticPool).

### Budget at 8192 MiB

These are **allocations to design to**, not measurements.

| Part | Count | Each | Total | Where it stands today |
|---|---|---|---|---|
| Main | 1 | 1,900 | 1,900 | 2,600 MEASURED. Needs step 3; upstream's floor is ~2,000 |
| Block | 1 | 1,200 | 1,200 | ~1,600 MEASURED |
| Road | 2 | 1,300 | 2,600 | ~1,450 MEASURED |
| Far | 1 | 900 | 900 | ~1,140 MEASURED |
| Shared elevation (or same-size allowance for private tiles) | 1 | 384 | 384 | 256 in each process |
| Reserve for job spikes and one replacement | 1 | 800 | 800 | none |
| **Sum** | | | **7,784** | |
| Left over | | | 408 | |

With today's sizes the same five processes give 2,600 + 1,600 + 2 x 1,450 + 1,140 = **8,240** (ESTIMATED), before any
spike reserve. So **the layout alone lands at about 8 GB, not safely under it.** Steps 3 to 5 have to win about 1 GB.

**Weakest row: main.** 1,900 is under upstream's own floor figure. If main cannot get below ~2,300, either one road
process must go when memory is tight, or the honest limit is ~8.5 GB.

### What it will cost

- MEASURED on setting 6: 22 % less CPU, and the first ground blocks ~15 % later. That run had lower detail too, so
  the layout's own cost is not known.
- MEASURED with a single road process: 3.2 GB less, but trees came minutes later and fewer road tiles were made. So
  two is the floor for roads.
- Far terrain will fill in slower at the start. That is the visible price, and it needs a look in the game.

## 7. Steps, each measured alone

Measure each on the same cold Chicago car drive: peak and mean memory, CPU seconds, time to first blocks and road
tiles, late blocks, tile counts, and a hash comparison of the output files.

**Step 0: settings only, no code (an hour of runs).** At `--max-ram-gb 8`:

| Run | Tests |
|---|---|
| `BNGE_DEM_MEM_TILES=64` | Is the private elevation cache worth its memory? |
| `BNGE_LATE=off BNE_PREFETCH_PROCS=1` | Two processes fewer. Late off drops its decisions: check the output |
| `--workers 1 --road-processes 2` plus the line above | Close to the target layout with full detail (6 processes) |
| All of them | The best that settings can do |

**If the last run stays above ~10 GB, the layout idea is weaker than I claim. Stop there and look at sizes inside the
processes first.**

1. **Split layout from detail**, and choose the compact layout when the limit is under what the large one needs.
2. **Close the watchdog's gaps**: register the late pool; shed share 1.25 to 1.0, with main counted apart; hold roads
   and prefetch too; one free-memory sum for both formulas.
3. **Bound main and the plans**: put photos, facts, placements and memos in main's shed list; one photo cache instead
   of two; a bound and a shed for the plan and chain stores; a memory limit for DuckDB.
4. **Ledger**, first only logging what it would have held, then acting. The rule in Rust beside `membudget.rs`.
5. **Replace workers by growth**, old one out first.
6. **Shared elevation store**, only if step 0 shows that 64 tiles costs time.
7. **Lighter workers**: no second import of `earthd`, rare modules loaded late.

## 8. Ideas, ranked by saving at the peak

Savings are ESTIMATED unless marked. They overlap: **do not add them up.** Baseline is 13.7 GB at setting 8.

| # | Idea | Wasted now | Peak saving | Basis | Effort | Risk | Exact output | Quickest test |
|---|---|---|---|---|---|---|---|---|
| 1 | Compact layout with full detail | 6 more processes, each with its own copies | 4-5.5 GB | Setting 6 gave 5.6 GB less (MEASURED), part of it from lower detail | 1-2 days | Slower far fill | Yes, if late decisions still run | Step 0, third run |
| 2 | Ledger | Jobs start with no room | Removes the overshoot: 2-3 GB on today's layout, ~1 GB on compact | Section 4 | 4-6 days | Late blocks if reserves are too big | Yes | Log-only mode |
| 3 | Watchdog gaps | 1.25 x limit accepted; late pool ignored | 1-2 GB | 0.25 x 8192 = 2,048 | 1 day | More sheds, more rereads | Yes | Share constant at 1.0, one run |
| 4 | Elevation cache 256 to 64 | Same tiles in every process | Up to 2.1 GB on 11 processes, 0.6-1 GB on 5 | 192 x 11; 128-192 x 5 | None | More unpacking | Yes | Step 0, first run |
| 5 | Main's shed list, one photo cache | Up to ~670 MB of photos never dropped | 0.5-1 GB | Section 2 | 1-2 days | Photos decoded again | Yes | Memory census of main |
| 6 | Bound plans and chain stores | Never dropped, never counted | Unknown, maybe 0.2-0.5 GB per road worker | No size known | 2-3 days | Plans loaded again from disk | Must be proven: plans depend on each other | Census of a road worker |
| 7 | Lighter workers | `earthd` imported in each | Unknown, maybe 50-150 MB each | A guess, not a figure | 1-2 days | Import order | Yes | Memory of a fresh idle worker with and without |
| 8 | DuckDB limit | None set | Unknown; matters on cold runs | Default is 80 % of RAM | Hours | Slow or failed query if too low | Must be checked: row order | Log its memory in a cold run |
| 9 | Shared elevation store | As 4 | ~0.2-0.6 GB over idea 4 at best | 384 once against 5 x 64-192 | 4-6 days | Locks, crash cleanup, two systems | Yes | Only after 4 |

## 9. Not verified

- **I ran nothing.** All sizes per process come from earlier runs or upstream's comments, and those were taken with
  different versions, places and settings.
- No Windows figure at all. The count there is private bytes, which leaves out mapped files and shared memory, so the
  same server shows a different number than on Linux.
- Plan stores and chain stores have no known size. If they are the bulk of a road worker, ideas 5 to 7 change order.
- `BNGE_LATE` is not in the list of switches that `blockcache.py` leaves out of cache keys (I searched for the name
  only). Turning it off may give new keys, so compare only cold runs with cold runs.
- The cache totals assume full caches. A cache with a 256-tile bound may hold 60 on a short drive; then idea 4 saves
  little.
- "Not seen" in the tables means I did not find a shed call, not that I proved there is none.
- Whether running late jobs in a road process keeps the same results as a separate process. It should, but the late
  run resets its plan store, which must not touch the road job's.
- The counts of processes for 16 threads are worked out from the code, not seen running.
