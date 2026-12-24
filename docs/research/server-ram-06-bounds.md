# Server memory 06: caches held to a limit before they fill

Date: 2026-12-23. Branch `perf/ram-bounds`. Every switch is off by default and the old path is kept. Nothing here has
run in a server yet: the numbers below are from one earlier snapshot (Auto, 11 processes, 16,390 MiB), from small
local timings, or worked out. Each is marked.

## In short

- Every cache asked for here can now be held to a byte cap, and **one limit is divided among all caches of all
  processes** when they start. Nothing has to be dropped later, so nothing fills up again.
- **At 8 GB the large layout does not fit, even with every cache at its smallest useful size**: 8,677 MB planned of
  8,192 (WORKED OUT from guessed working memory). The server says so in its log. With five processes it fits, and
  each road process gets ~920 MB for its caches.
- Merged plan sets are the easy win: 1,300 MiB held, and merging one again costs milliseconds, not the 1.6 s that the
  memo was made for.

## Switches

| Switch | What it does |
|---|---|
| `BNGE_MEM_CAPS=1` | Divides the server's limit (`--max-ram-gb`) over its processes and their caches |
| `BNGE_MEM_CAP_MB=plans=48,dem=64` | Sets single caps by hand, in every process, with or without the first |
| `BNGE_MEM_ADMIT=1` | A far tile or far building job starts only when there is room for it |
| `BNGE_SHED_MORE=1` | A memory shed also drops plan sets and sea rasters, and in the main process its photos |
| `BNGE_MMAP_KB=1024` | Linux: freed blocks of this size go back to the system at once |
| `BNGE_TRIM_JOB_S=2` | Linux: freed memory is given back after a job too, at most every 2 s |
| `BNGE_TRIM_S=5` | Linux: the regular trim every 5 s instead of 20 |
| `BNGE_CACHE_LOG_S=30` | A log line per process: each cache's size, cap, hits and misses, and the time spent trimming |

Cache names: `mapdata`, `cip`, `dem`, `plans`, `chunks`, `photo`, `sea`. **`mapdata` and `cip` have a cap but do not
read it yet**: their owner calls `memcaps.cap("mapdata")`. Until then the total is not held, as map layers were the
largest part (5,264 MiB).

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

Per process: its working memory (a guess, 300-900 MB by kind) and 8 % of the limit for peaks are set aside. The rest is
shared by kind of process, then by cache. No cache goes under the size one job needs.

Caps worked out for 8,192 MB, in MB:

| Process | Map | CIP | Elevation | Plans | Chunks | Photos | Sea |
|---|---|---|---|---|---|---|---|
| Large layout, road (x3) | 105 | 26 | 33 | 44 | - | - | 11 |
| Large layout, main | 96 | 16 | 24 | 24 | - | 55 | 10 |
| Five processes and a photo process, road (x2) | 443 | 111 | 138 | 185 | - | - | 46 |
| Same, main | 231 | 33 | 99 | 33 | - | 231 | 33 |

- The far burst is not in the plan; it already starts only when there is room.
- A cap only ever lowers a cache's old bound, but for plan sets, where it replaces the count.
- **Admission:** the watchdog's last reading of free room, less 300 MB for each far or far building job started in the
  last 15 s. One job of each pool may always run. Blocks and roads never wait. The 300 MB is a guess.

## How to measure each

Same cold drive, `BNGE_CACHE_LOG_S=30` in every run. Compare peak and mean memory, CPU seconds, time to first blocks,
late tiles, and hashes of the output.

| Run | Settings | Shows |
|---|---|---|
| A | none | baseline with hit counts |
| B | `BNGE_MEM_CAP_MB=plans=64` | up to ~600 MiB less (1,300 to at most 704); plan misses show the CPU cost |
| C | `BNGE_MEM_CAP_MB=dem=64` | up to ~1,490 MiB less (2,190 to at most 704) |
| D | `BNGE_TRIM_JOB_S=2`, then `BNGE_MMAP_KB=1024` | up to ~1,000 MiB less; trim seconds in the log |
| E | `--max-ram-gb 8 BNGE_MEM_CAPS=1 BNGE_MEM_ADMIT=1 BNGE_SHED_MORE=1` | does the limit hold with 11 processes? I expect not |
| F | E with `--workers 1 --road-processes 2 BNGE_LATE=off` | the same with fewer processes |

**What would prove this wrong:** if hits fall sharply in E or F and CPU rises by more than ~5 %, the caps are too small
and the division needs the measured working sets, not my tables. E and F mean little until map layers and CIP read
their caps.

## Not verified

- No server run, no Windows run, no output comparison on a real place. Only unit tests: the new ones and the existing
  ones for the budget, watchdog, pools, elevation, sea, chunks, photos and workers.
- The working memory, weights, shares, floors and 300 MB a job are guesses from one snapshot.
- A cap on sea rasters can make a cell be read a second time sooner, which writes its ~9 MB fast copy to disk. Watch the
  disk writes on a coast.
- The dividing rule is in Python, though the project wants new server logic in Rust: this machine may not build. Move it
  beside `membudget.rs` if it proves useful.
- The late pool is still not known to the watchdog, and its shed share is still 1.25.
