# Server memory 06: caches held to a limit before they fill

Date: 2026-12-23. Branch `perf/ram-bounds`. Every switch is off by default and the old path is kept. The first version
has run on the test PC (one run a setup). The new division and two layouts ran there on 2026-12-24. **The changed rule
of `fit` (section 6) has not run in a server: only the layout it picks at 8 GB has, set by hand.**

## In short

- One limit is divided among all caches of all processes when they start.
- MEASURED, one cold drive each, whole server:

| Setup | Peak MiB | CPU s |
|---|---|---|
| Auto, all off | 17,200 | 1,231 |
| Auto, plan sets 64, elevation 64, trim after jobs, other branch's map switches | 12,623 | 1,226 |
| 8 GB, first division, 12 processes at most | 8,820 | 1,520 |
| Same, `--workers 1` (which did not take effect) | 9,082 | 1,462 |

- At 8 GB the first division gave map layers 96-105 MB a process, and blocks read them 5.4 times as often. So the
  division now follows the measured cost of a miss, and `BNGE_LAYOUT=fit` starts fewer processes, each with room.
- At 8 GB, `fit` gives 7 processes in place of 11-12: main, 2 block, 2 road, 1 far, 1 late. That layout, set by hand,
  peaked at 7,254 MiB (MEASURED, one run). The first `fit` chose 1 block and 3 road, which was worse (section 6).
- **These numbers rest on one place, one drive and one PC with 8 threads.**

## Switches

| Switch | What it does |
|---|---|
| `BNGE_MEM_CAPS=1` | Divides the server's limit (`--max-ram-gb`) over its processes and their caches |
| `BNGE_MEM_CAP_MB=plans=48,block.mapdata=192` | Sets caps by hand, in every process or in one kind, with or without the first. With the first, the rest is divided round them |
| `BNGE_LAYOUT=fit` | Fewer processes where the limit has no room for all (section 6) |
| `BNGE_LAYOUT=fit-roads` | The first version of `fit`: keeps a third road process before a second block process |
| `BNGE_LAYOUT=asis` | `--workers` and `--road-processes` taken as written; `--workers` written also means no far burst |
| `BNGE_LAYOUT=block=1,road=2,far=1,farbld=0,late=1` | As `asis`, and these counts by hand |
| `BNGE_WATCH_LATE=1` | The watchdog may also replace the late process |
| `BNGE_MEM_ADMIT=1` | A far tile or far building job starts only when there is room for it |
| `BNGE_SHED_MORE=1` | A memory shed also drops plan sets and sea rasters, and in the main process its photos |
| `BNGE_MMAP_KB=1024` | Linux: freed blocks of this size go back to the system at once |
| `BNGE_TRIM_JOB_S=2` | Linux: freed memory is given back after a job too, at most every 2 s |
| `BNGE_TRIM_S=5` | Linux: the regular trim every 5 s instead of 20 |
| `BNGE_CACHE_LOG_S=30` | A log line per process: each cache's size, cap, hits and misses, and the time spent trimming |

Cache names: `mapdata`, `cip`, `dem`, `plans`, `chunks`, `photo`, `sea`. Kinds of process: `main`, `block`, `road`,
`far`, `farbld`, `late`, `photo`.

## 1. Merged plan sets

- **Why 16 a planner:** no measured reason found. The memo came in when merging was done in Python and cost ~1.6 s for a
  set of tiles (comment in the code). The merge moved to Rust later, and the 16 stayed. The size note (~1 MB) was wrong.
- **What a set costs:** 189 bytes a road segment (MEASURED locally, made-up roads). 8-10 MB is then ~45,000-50,000
  segments. 48 of the 189 bytes are cutting data, empty for most roads.
- **What merging again costs:** 16 ms for 40,000 segments (MEASURED locally, one run, roads that do not meet). Real roads
  join, so expect more. The slope data beside each segment has its own memo and is mostly not read again.
- **Can sets share their cells' parts?** No. A set is not its cells joined end to end: roads are sorted across cells,
  heights at cell edges are made equal, side roads are trimmed, and each segment points at its neighbour by its
  position in the set. What is shared already are the plans that the merge did not change.
- **The change:** all sets of a process together are held to a cap, least recently used first. The last one always
  stays. Sizes now include the arrays, the slope window and the changed plans. The test compares every bit of sets made
  with and without the cap.
- **Not counted:** the planners' other data (316 MiB in the snapshot).

## 2. Elevation tiles

Three ways, for 2,190 MiB held today (1,435 of it the same tiles in other processes):

| | Memory | Disk | Windows |
|---|---|---|---|
| **Packed on disk, 64 tiles a process** | at most 64 MiB each: 704 for 11, 320 for 5 | as now | the same as Linux |
| Plain files, mapped (`BNGE_DEM_MIRROR_ZSTD=0`) | shared, and the system can drop it | 1 MB a tile, not ~0.15. The 3 GB budget holds ~2,900 tiles, not ~20,000. 1.1-3.1 GB more writes on a cold visit (upstream) | a file in use cannot be deleted, so the clean-up skips it and the folder can pass its budget |
| A shared memory store | one copy | as now | works, but must be counted by hand |

**Suggestion: the first.** A miss costs ~0.5-0.7 ms (upstream's figure), so 100 misses in a road tile are ~60 ms. The
log's `dem` misses times 0.6 ms give the real cost. If that passes ~2 % of the CPU, look at the others. It needed no
preparation beyond a cap that ignores mapped tiles. I did not build a shared store or change the plain files.

## 3. Freed memory (1,009 MiB)

- **Today (Linux):** at most two malloc arenas a process, and `malloc_trim` every 20 s and after a shed. So the
  1,009 MiB is what was freed since the last trim, ~90 MiB a process.
- **Why it stays:** glibc keeps freed blocks under a size threshold, and raises that threshold each time a larger block
  is freed. After that, 1 MB tiles come from the heap and stay there.
- **MEASURED locally** (3,000 arrays of 1 MB mixed with small ones, 2 runs each, on a PC in use):

| | Held after freeing 256 tiles | Time for each 1 MB array |
|---|---|---|
| Today | 392 MB (129 after a trim of 15-19 ms) | ~0.13 ms |
| Fixed threshold | 135 MB | ~0.41 ms |

- So the threshold costs ~0.3 ms for each MB allocated in large blocks. A job that allocates 10 GB in all would pay ~3 s
  (WORKED OUT). **Try the trim after a job first**; the threshold only helps more if the peak is inside a job.
- **Windows:** nothing to add. Its heap gives blocks over ~0.5 MB back at once (from its documentation, not tested here),
  and upstream measured that compacting gave almost nothing (12.65 to 12.60 GB).
- The desktop here has transparent huge pages on "always", which can bring trimmed memory back in 2 MB pieces. Check
  that setting on the test PC.

## 4. Sheds

`BNGE_SHED_MORE` adds plan sets, sea rasters and the main process's photos. Height chunks and the workers' photos were
dropped already. Sea cells still waiting for their sea floor stay, as dropping them would ask the data server again.

## 5. One limit for all caches

Per process, its working memory is set aside, and 8 % of the limit for peaks. Then:

1. **Small caches get a fixed size:** cell archive 8 MB (it hits 1-9 % outside road processes, whatever its size),
   elevation 32 (95-96 % hits at ~30 in block and road), plan sets 24-40 (98 % at 33 in road), sea 8, photos 16, height
   chunks 64 in block processes.
2. **Map layers get the rest**, up to 384 MB each. Least: 192 in block processes, 96 elsewhere. A miss costs 38-72 ms.
3. What is still left grows the small caches, to at most 64 MB each.

How strongly each kind pulls: block 3, road 2.5, main, far and far building 1, late 0.7. The base is the misses that the
96 MB cap added (MEASURED, one run each): block ~6.5 for each MB taken, main ~3.8, far building ~2.2, far ~1.9. Road and
main are set by hand: road tiles are waited for and their hit rate fell from 83 to 61 %; main's work mostly is not.

Working memory (process memory and swap, less the caches held), MEASURED in the two 8 GB runs, MiB:

| Process | Median | 90th percentile | Most | Set aside |
|---|---|---|---|---|
| main | 992-1,022 | 1,310-1,389 | 1,577 | 1,350 |
| block | 707-800 | 974-985 | 1,190 | 950 |
| road | 434-478 | 680-692 | 1,032 | 700 |
| far | 137-204 | 353-376 | 501 | 350 |
| far building | 200-211 | 312-336 | 437 | 330 |
| late | 206-227 | 280-349 | 566 | 350 |

A photo process did not run: its 300 is a guess. If several processes peak at once, the total still passes the limit
for a while, and the watchdog acts.

Map layers a process, WORKED OUT for 8,192 MB:

| Layout | Main | Block | Road | Far | Late | Planned |
|---|---|---|---|---|---|---|
| All 11 | 96 | 192 | 96 | 96 | 96 | 10,055: does not fit |
| `fit-roads`: 1 block, 3 road, 1 far | 176 | 353 | 297 | 176 | 152 | 8,192 |
| `fit`: 2 block, 2 road, 1 far | 144 | 288 | 216 | 144 | 130 | 8,192 |

**Admission:** the watchdog's last reading of free room, less 300 MB (a guess) for each far or far building job started
in the last 15 s. One job of each pool may always run. Blocks and roads never wait.

## 6. The number of processes (`BNGE_LAYOUT`)

- Before, a low limit kept all processes and starved them. One block process was only possible on the small memory tier,
  which also turns off shadow removal and colour matching. `fit` leaves the tier alone: those stay on.
- **Steps, in order, until it fits:** one late process, two block processes, no photo process, two far, far buildings
  in the road processes (after the road tiles), three road, one far, two road, one block, one road. The order is my
  judgement, but for the last three: those follow the measurement below.
- One late process always stays: it completes what was built before its lidar arrived.

**What was measured** (cold car drive, 8 GB limit, one run each, build b1afe7deb):

| Layout | Extra switches | Peak MiB | Mean MiB | CPU s | Blocks, median s |
|---|---|---|---|---|---|
| 1 block, 3 road (first `fit`) | - | 7,623 | 5,517 | 1,110 | 94 |
| 2 block, 2 road | - | 7,254 | 5,242 | 1,019 | 70 |
| 1 block, 3 road | `BNGE_ROADS_SPLIT_KEPT`, `BNGE_PLACES_BUS` | 7,080 | 5,265 | 1,066 | not looked up |
| 2 block, 2 road | the same two | 7,164 | 5,056 | 979 | 64 |

- So a second block process is worth more than a third road process. `fit` now drops the third road process first.
- **Where the estimate was off.** The division handed out 8,192 MB in all four runs: 655 (8 %) kept free, and 7,537 for
  the processes. They peaked at 7,080-7,623, so 94-101 % of 7,537 (WORKED OUT). The sum for the processes was about
  right, and the 8 % kept free was the part not used.
- So the amounts set aside for each process stay as they were. Four totals from two layouts cannot say which kind of
  process is too high.
- **The change:** when `fit` judges a layout, it now keeps 5 % free instead of 8 %. The most a run went over was 1 %. At
  8 GB anything from 0 to 7.7 % gives this same layout.
- The division itself still keeps 8 % free, so the caches get no more than before.
- An earlier build with 2 block and 2 road processes, and the first division, once went over 8,192 MB for about a second
  (1 of 3 runs). The peak can still do that.

**What `fit` picks** (WORKED OUT with the server's own rules, a PC with 32 GB of RAM):

| Limit | Threads | Without `fit` | `fit` | Needed + 5 %, MB | First version of `fit` |
|---|---|---|---|---|---|
| 6 GB | 8 or 16 | small tier: 1 block, 2 road, 1 far | not used: the small tier keeps its own | - | the same |
| 8 GB | 8 | 2 block, 3 road, 3 far, far building, 1 late | **2 block, 2 road, 1 far, 1 late** | 7,970 | 1 block, 3 road, 1 far, 1 late |
| 8 GB | 16 | 3 block, photo, 4 road, 3 far, far building, 2 late | **2 block, 2 road, 1 far, 1 late** | 7,970 | 1 block, 3 road, 1 far, 1 late |
| 10 GB | 8 | as at 8 GB | 2 block, 3 road, 2 far, far building, 1 late | 10,176 | the same without far building |
| 10 GB | 16 | as at 8 GB | 2 block, 3 road, 2 far, 1 late | 9,648 | the same |
| 12 GB | 8 | as at 8 GB | all kept | 10,866 | the same |
| 12 GB | 16 | as at 8 GB | 2 block, 4 road, 3 far, far building, 1 late | 11,854 | the same |

- Only the 8 GB layout has run, and only on 8 threads. The 10 GB one on 8 threads is the tightest: 64 MB to spare.
- At 10 GB, 16 threads get no far building process and 8 threads do: with 4 road processes to start from, that step
  comes before the one to 3 road processes.
- At 6 GB the small tier's plainer picture (no shadow removal or colour matching) stays. With the desktop tier forced
  (`BNGE_BUDGET=desktop`), `fit` would give 1 block, 1 road, 1 far, 1 late.
- An option written on the command line is never changed by `fit`; the log warns when the result does not fit.
- The lean and small tiers keep their own layouts.

## How to measure each

Same cold drive, `BNGE_CACHE_LOG_S=30` in every run. Compare peak and mean memory, CPU seconds, time to first blocks,
late tiles, and hashes of the output.

| Run | Settings | Shows |
|---|---|---|
| A | none | baseline with hit counts |
| B | `BNGE_MEM_CAP_MB=plans=64` | up to ~600 MiB less (1,300 to at most 704); plan misses show the CPU cost |
| C | `BNGE_MEM_CAP_MB=dem=64` | up to ~1,490 MiB less (2,190 to at most 704) |
| D | `BNGE_TRIM_JOB_S=2`, then `BNGE_MMAP_KB=1024` | up to ~1,000 MiB less; trim seconds in the log |
| E | `--max-ram-gb 8 BNGE_MEM_CAPS=1 BNGE_MEM_ADMIT=1 BNGE_SHED_MORE=1 BNGE_WATCH_LATE=1`, and the switches of the Auto row | the new division alone, 11 processes |
| F | E with `BNGE_LAYOUT=fit` | fewer processes, each with room (at 8 GB: 2 block, 2 road, 1 far, 1 late) |
| G | E with `BNGE_LAYOUT=fit-roads` | one block and three road processes instead |
| H | the first 8 GB setup with `BNGE_MEM_CAP_MB=block.mapdata=192` | the block processes' map layers alone |

**What would prove this wrong:** in F, block map loads still far over 802, or road and far tiles later than in the
12-process run at 8 GB. Then CPU cores, not cache room, were the limit, and fewer processes cost more than they save.

## Not verified

- The changed `fit`: unit tests only. Its 8 GB layout ran by hand, one run each way; repeats are running. No other
  layout in the table has run.
- Other places, 16 threads, Windows, longer drives and other memory sizes.
- That the picture is the same at 8 GB: from reading the code (tier, shadow removal, colour matching and late work do
  not change). Not seen in the game.
- The measured inputs are one run each, and the runs did not do the same amount of work.
- The saved areas' fast mode starts road processes by free memory, up to 24, outside this plan. It can pass the limit.
- A cap on sea rasters can make a cell be read a second time sooner, which writes its ~9 MB fast copy to disk.
- The dividing rule is in Python, though the project wants new server logic in Rust: this machine may not build. Move it
  beside `membudget.rs` if it proves useful.
- The shed share is still 1.25.
