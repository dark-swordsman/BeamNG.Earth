# Server memory 01: what fills it

Date: 2026-12-23. Measured on a second Linux PC (i7-7700K, 8 threads, 31 GB, Python 3.14, glibc 2.44), not on the PC
the game is played on.

- **MEASURED**: from a run here, method in section 1. **CODE-READ**: what the code says. **ESTIMATED**: arithmetic, shown.
- Units: MiB everywhere. "Anonymous" is a process's own memory, in RAM or swapped out. "PSS" also counts mapped files,
  with shared pages divided among the processes that share them.

## In short

1. **The ~17.5 GB peak is mostly the same data, held once in every process.** Of the 9.2 GB in arrays and byte blocks
   of 64 KB or more, **6.3 GB are copies** of something another process (or the same one) holds too.
2. **The four largest owners are two thirds of it:** map layers (5,264, of which 1,554 is no longer in the cache but
   still held), elevation tiles (2,190), merged plan sets (1,300) and the cell archive reader (1,334).
3. **It is resting data, not work.** Jobs' own temporary arrays were 21 MiB at the snapshot. After the drive, with
   nothing left to do, 14.4 GB is still held, with the same ranking.
4. **Freed memory that malloc kept is 1.0 GB at Auto and 1.3 GB at the 8 GB setting.** Useful, but not the main cause.
5. **At `--max-ram-gb 8` the limit never held during the drive** (peak 13.2-14.1 GB). Sheds gave back 18 GB in
   total, and the caches were full again within about a minute.
6. **With the changes, 3 runs each:** the 8 GB setting peaks at **7.0 GB instead of 13.7**, with 23 % less CPU, and the world is
   ready sooner. Auto peaks at 13.2 GB instead of 17.5. Section 8.
7. A fresh worker costs ~108 MiB. Processes are dear for what they fill, not for being there.

## 1. Method

- **Workload:** a recorded 300 s car drive through central Chicago, cold cache, replayed without the game, then left
  until the server had nothing to do. Same recording and same starting cache in every run.
- **Sizes** come from plain runs: each process's `smaps_rollup`, once a second.
- **Owners** come from separate runs with `BNGE_MEMPROBE` on (branch `perf/mem-probe`, off by default). At a chosen moment
  each process forks. The frozen copy reads its own memory map and malloc's counters, then walks every Python object
  from the caches it knows by name. Each byte goes to the first owner that reaches it.
- The peak is a plateau, not a spike: the snapshot is taken on it, ~285 s after the server started. The probed runs peaked at
  17,394-17,734 against 17,586 without the probe, so the probe does not change the size much. It does cost
  CPU, so no timings are taken from those runs.

| Cold runs (MiB) | Peak PSS | Mean PSS | End PSS |
|---|---|---|---|
| Auto, plain | 17,586 | 13,328 | 15,410 |
| Auto, probed, 3 runs | 17,394-17,734 | 12,388-12,699 | 14,279-15,497 |
| 8 GB, probed, 2 runs | 13,211-14,132 | 9,795-10,208 | 8,338-8,651 |

## 2. The peak, by owner

MEASURED, Auto, one snapshot of 11 processes. The run's own peak was 17,498 PSS. At the snapshot PSS was 16,916: 16,270 of
own memory and 646 of mapped files. The table is own memory with what was swapped out, 16,390.

| Owner | main | block x2 | road x3 | far x4 | far bldg | **All** |
|---|---|---|---|---|---|---|
| Map layers in the cache, columns | 12 | 477 | 860 | 1,009 | 315 | **2,674** |
| Memos kept on those layers | 1 | 224 | 514 | 164 | 132 | **1,036** |
| Map layers dropped from the cache, still held | 82 | 329 | 650 | 426 | 66 | **1,554** |
| Cell archive reader (`cip`) | 180 | 332 | 332 | 353 | 138 | **1,334** |
| Other map data | 27 | 40 | 172 | 35 | 11 | **285** |
| Elevation tiles | 22 | 512 | 449 | 1,024 | 183 | **2,190** |
| Merged plan sets | 42 | 247 | 493 | 517 | 0 | **1,300** |
| Other planner data | 9 | 216 | 51 | 40 | 0 | **316** |
| Bridge and tunnel stores | 0 | 72 | 70 | 0 | 13 | **155** |
| Sea and lake rasters | 13 | 46 | 43 | 214 | 16 | **332** |
| Ground photo and height chunks | 53 | 216 | 0 | 177 | 0 | **447** |
| Photo tiles | 111 | 0 | 0 | 0 | 0 | **111** |
| Airports table | 33 | 0 | 0 | 85 | 0 | **118** |
| Running jobs' own data | 20 | 0 | 0 | 1 | 0 | **21** |
| Code, modules, objects with no named owner | 118 | 83 | 121 | 260 | 38 | **621** |
| Other small owners | 190 | 83 | 266 | 83 | 9 | **630** |
| Native memory in use (Rust, C, libraries) | 210 | 291 | 364 | 451 | 47 | **1,363** |
| Freed, still held by malloc | 181 | 305 | 399 | 75 | 49 | **1,009** |
| Free inside Python's small-object pools | 157 | 39 | 46 | 22 | 6 | **270** |
| Malloc overhead, holes, unnamed areas | 58 | 19 | 245 | 64 | 10 | **397** |
| Thread stacks, libraries' data | 14 | 6 | 13 | 12 | 3 | **48** |
| Small objects the walk did not reach | 10 | 43 | 129 | 0 | 0 | **182** |
| **All** | **1,544** | **3,580** | **5,218** | **5,013** | **1,036** | **16,390** |

**What is not explained:**

- Native memory (1,363) is counted, but not split by who asked for it.
- 397 of malloc overhead and 182 of small objects have no owner. With the 621 of "no named owner" that is 1,200, 7 %.
- The snapshot is 582 below the run's one-second maximum. Section 5 shows job spikes large enough to cover that. Which
  jobs ran in that second was not recorded.
- Mapped files (646 of PSS) are mostly in main: graphics driver, gravity table, libraries. They are not cache.

**Idle, after the drive:** 14,389 in total. Three things changed: one far process fewer (the burst), freed memory down from
1,009 to 173, and nothing else by more than a few percent.

**At 8 GB** (12,086 at the same moment): map layers 2,204, memos 705, dropped but held 961, `cip` 1,183, elevation 669,
plan sets 1,049, native 959, freed 1,275. Copies are 3,976 of 6,049.

### The same data in several processes

Arrays and byte blocks of 64 KB or more, compared by content:

| | Held | Copies |
|---|---|---|
| Map layers' columns | 2,323 | 1,700 |
| Elevation tiles | 2,190 | 1,435 |
| `cip` | 1,180 | 1,105 |
| Merged plan sets | 1,186 | 836 |
| Dropped map layers | 545 | 467 |
| Sea | 331 | 246 |
| Ground photo and chunks | 452 | 115 |
| **All** | **9,198** | **6,308** |

Merging equal pages in the system (KSM) would find only 1,673 of this, as equal arrays do not start at the same place in a page.

## 3. How full each cache is at the peak

| Cache | Held per process | Bound |
|---|---|---|
| Map layers | 285-477 real, by an estimate of 360-366 | 384 by the estimate. Memos are not in it, so road processes go over |
| Elevation | 256 tiles in blocks and far, 130-183 in road and far building; 1 MiB each | 256 tiles |
| Merged plan sets | 16 sets a planner, **8-10 each** | 16 sets. The code's comment says ~1 each |
| Sea | 10-24 cells, 10-134 in all | cells, not bytes |
| Photo tiles | 96 in main. 0 in workers, which drop them after each job | 512 tiles |

- **"A dense decoded map cell is ~83 MB, mostly fixed-width text padding":** size plausible, not confirmed. The densest
  cell is 131-152 with all layers and memos. Text columns are the largest type of map data, up to ~2.8 GB over all
  processes. That is an upper bound: two views of one buffer may be counted twice.
- **"Imagery, sea and ground photo do not answer a shed":** half right. Workers do drop photo tiles and height chunks.
  Sea rasters, ground photo fields, `cip` and plan sets did not answer.

## 4. The main process

MEASURED, anonymous memory, one probed Auto run. Main grows to ~2.4 GB first, then a shed takes it to ~1.5.

| Main, MiB | 4 s | 40 s | 116 s | At the server's peak (other run) |
|---|---|---|---|---|
| All | 2,285 | 2,204 | 2,429 | 1,544 |
| Elevation tiles | 256 | 256 | 256 | 22 |
| Map columns: roads, infrastructure, buildings | 271 | 268 | 288 | 12 |
| Sea | 99 | 134 | 83 | 13 |
| Photo tiles | 96 | 96 | 96 | 111 |
| Dropped map layers | 94 | 96 | 126 | 82 |
| Freed, still held | 428 | 94 | 344 | 181 |
| Native | 185 | 291 | 241 | 210 |

Main fills the same caches as a worker. That happens whatever the limit is, because it is work main does itself: the
threads running then were restoring the far field and preparing sea and vegetation. One vegetation build held another 105 of
temporary arrays.

## 5. What one job adds

A job's highest memory less what the process held before it. First jobs also fill caches, so these are upper values.

| Job | Largest |
|---|---|
| Block build (`items_from_layers`: bus and rail stations) | 1,340-1,390 |
| Road geometry, same code | 795-1,063 |
| Geometry prepared by the late pool | ~1,000 |
| Block plan (`_near_pack`) | 710-780 |
| Vegetation (`_shift_max`) | 560-615 |
| Ground photo | ~510 |
| Far tile, far geometry | 315-385 |
| Signs | 330-405 |

Most jobs add little (the medians are small). But one bad block build alone is a sixth of an 8 GB limit, so
**bounding caches is not enough on its own.**

## 6. Who holds the dropped map layers

1,554 at Auto. Asked by following references back from each layer (one run):

- `MapData._lane_context`: 16 layers in **every** process, 29-38 of columns each, ~375 in all. Nothing else holds them.
- `roads._PLACEMENT_LRU`: 26-28 in each road process.
- `roadcorners._CACHE`: ~14 in each road process, 22 in main.
- A planner's `_road_stages`: 1-5 in block processes.
- 14 layers (~12) in each road process have no named holder within nine steps.

## 7. Why the 8 GB setting does not hold

MEASURED in one probed run: 6 shed requests, 37 processes dropped caches, 17,958 given back in total.

- Each request left 811-4,164 with processes that were not asked. The rule skips any under 1.25 times an equal share.
- Caches refilled within ~60 s and the next request came. The far field took 266-279 s against 158 s at Auto.
- Dropping caches after they fill costs time and does not hold the limit. **Caches must be kept small from the start.**

## 8. Changes measured

All cold runs of the same drive. **"1 run" is a screening result, not proof.** Peak, mean and end are PSS in MiB. "Repeats"
are map layers a process loads again after dropping them.

### The best setups, 3 runs each

Commit 4415f9439 (b1afe7deb and the probe). "No switches" at 8 GB is 3 runs on dce418236 and one on the new commit; at Auto it is
the 3 runs further down.

- **Both:** `BNGE_MAP_RELEASE=1 BNGE_CIP_LEAN=1 BNGE_SHARED_TABLES=1 BNGE_TRIM_JOB_S=2 BNGE_LAZY_TAGS=1 BNGE_ROADS_SPLIT_KEPT=1
  BNGE_PLACES_BUS=1`
- **8 GB also:** `--max-ram-gb 8 BNGE_MEM_CAPS=1 BNGE_MEM_ADMIT=1 BNGE_SHED_MORE=1 BNGE_WATCH_LATE=1
  BNGE_LAYOUT=block=2,road=2,far=1,farbld=0,late=1`
- **Auto also:** `BNGE_MEM_CAP_MB=plans=64,dem=64`

| | 8 GB, no switches | 8 GB, best | Auto, no switches | Auto, best |
|---|---|---|---|---|
| Peak, each run | 13,275 / 13,875 / 13,862 / 13,741 | 7,164 / 6,793 / 7,133 | 17,200 / 17,730 / 17,657 | 12,583 / 13,466 / 13,500 |
| Peak, mean of runs | 13,688 | **7,030** | 17,529 | **13,183** |
| Mean | 10,529 | 5,615 | 13,369 | 9,951 |
| End | 9,729 | 6,481 | 15,659 | 11,922 |
| Seconds over 8,192, of ~345 | 275-298 | 0 | | |
| core-s | 1,269 | 978 | 1,218 | 1,183 |
| Blocks, median / p95 s | 80 / 101 | 66 / 76 | 79 / 107 | 78 / 101 |
| First road s | 104 | 97 | 110 | 103 |
| Road tiles, median s | 7.1-8.9 | 5.8-6.3 | 7.8-9.9 | 5.7-6.0 |
| Road tiles late | 2-5 | 0 | 5 | 2 |
| Far field s | 266 | 251 | 159 | 152 |
| Tree tiles, median s | 29-136 | 13-20 | 81-237 | 21-25 |
| Shed requests / processes replaced | 5 / 4-5 | 0 / 0 | 0 / 0 | 0 / 0 |

- The far field at 8 GB still takes ~100 s longer than at Auto, with or without the switches.
- The layout that `BNGE_LAYOUT=fit` picks (1 block, 3 road) was worse: blocks ~20-27 s later (1 run each).
- What is left at the 8 GB peak: block 2,060 (two), road 1,940 (two), **main 1,880**, far 550, late 600. Main is now the
  largest single process.

### Letting dropped map layers go (`BNGE_MAP_RELEASE=1`), Auto, 3 runs each, taken in turn

| | Off | On |
|---|---|---|
| Peak | 17,245 / 17,363 / 17,581 (17,396) | 16,838 / 16,550 / 16,430 (**16,606**) |
| Mean | 13,269 | 12,649 |
| End | 15,661 | 14,495 |
| core-s | 1,223 | 1,216 |
| Map loads | 8,119 | 7,909 |
| Layers held outside the cache at the end | 596 | 54 |

- 790 less at the peak (4.5 %), at no CPU cost. The ranges do not overlap.
- A probed run shows dropped-but-held layers at 239 instead of 1,554. The peak falls by less because other caches were fuller
  in that snapshot.
- The median block came ~4-5 s later in each pair (6 blocks a run). The slowest blocks, roads and far field did not change.
- Counting memos in the cache's limit on top (`BNGE_MAP_COUNT_MEMOS=1`, 1 run): no lower peak, 6 % more CPU. Not worth it at
  Auto alone.

### All switches, Auto, 3 runs each

"All" is `BNGE_MAP_RELEASE=1 BNGE_CIP_LEAN=1 BNGE_SHARED_TABLES=1 BNGE_TRIM_JOB_S=2 BNGE_MEM_CAP_MB=plans=64,dem=64`.
"Compact" is `BNGE_LAZY_TAGS=1` on top.

| | Off | All | All, compact |
|---|---|---|---|
| Peak | 17,200 / 17,730 / 17,657 (17,529) | 12,623 / 12,735 / 13,100 (**12,819**) | 12,976 / 12,772 / 13,604 (**13,117**) |
| Mean | 13,369 | 9,936 | 10,006 |
| End | 15,659 | 12,149 | 11,905 |
| core-s | 1,218 | 1,229 | 1,196 |
| Map loads (repeats); first two: runs 2-3 | 8,300-8,335 (5,124-5,133) | 8,255-8,578 (4,976-4,983) | 3,666-3,899 (418-457) |
| Road tiles, median s | 8.6 / 7.8 / 9.9 | 7.8 / 8.4 / 8.7 | 7.4 / 5.2 / 6.1 |
| First road / far field, mean s | 110 / 159 | 111 / 159 | 108 / 157 |
| Tree tiles measured, and median s | 118 at 237, 192 at 81, 192 at 81 | 128 at 134-135 in all three | 212 at 26, 238 at 24, 209 at 28 |

- **4.7 GB less at the peak (27 %).** CPU, roads and far field did not change measurably.
- **Compact text brings the trees sooner:** 24-28 s in all three runs. The seven Auto runs without switches gave 79-237 s. The likely
  reason is less reloading in the road processes; this was not traced.
- "All" without compact text had later trees (134-135 s) than two of the three "off" runs. Use the two together.
- Compact text does not lower the peak at Auto: the room fills with more layers. It ends the reloading instead.
- Transparent huge pages are "always" on this PC. "All" without them peaked at 12,632 (1 run): no difference that matters.
- Run 1 of each side is from commit 8b4b4e321, the rest from dce418236. With the switches off, nothing between them is meant
  to change what the server does.

### An earlier step at `--max-ram-gb 8`: the small layout, 3 runs each

One commit (dce418236). "Small, compact" is defined under the next heading.

| | No switches | Small, compact |
|---|---|---|
| Peak | 13,275 / 13,875 / 13,862 (13,671) | 7,920 / 7,819 / 8,249 (**7,996**) |
| Mean | 10,469 | 6,555 |
| End | 9,976 / 9,192 / 10,824 | 7,322 / 7,406 / 7,424 |
| Seconds over 8,192, of ~350 | 275 / 296 / 275 | 0 / 0 / 1 |
| core-s | 1,272 | 1,098 |
| Road processes replaced for being too large | 5 / 4 / 4 | 0 / 0 / 0 |
| Shed requests | 5 / 5 / 5 | 3 / 3 / 3 |
| First road s | 107 / 106 / 103 | 111 / 113 / 110 |
| Road tiles, median s | 8.5 / 8.9 / 7.1 | 11.7 / 12.2 / 7.3 |
| Road tiles, p95 s | 90 / 89 / 86 | 96 / 97 / 95 |
| Blocks, median / p95 s (means) | 80 / 102 | 84 / 103 |
| Far field s | 261 / 272 / 268 | 277 / 276 / 274 |
| Tree tiles measured, and median s | 128 at 134, 128 at 136, 230 at 30 | 128 at 138, 125 at 253, 160 at 80 |

- **42 % less at the peak and 14 % less CPU**, for roads, blocks and far field that come ~3-7 % later.
- It went over the limit for one second in one of three runs.
- Tree times swing as much without switches. One run says nothing about them.

### At `--max-ram-gb 8`: how we got there (1 run each)

"Capped" is the switches above without the hand-set caps, plus `BNGE_MEM_CAPS=1 BNGE_MEM_ADMIT=1 BNGE_SHED_MORE=1`.
"Small" is the same with 2 block, 2 road and 1 far process and no far burst. "Compact" is `BNGE_LAZY_TAGS=1`.

| | No switches | Capped | Capped, compact | Small | Small, compact |
|---|---|---|---|---|---|
| Peak | 13,364 | 8,750 | 8,640 | 7,783 | **7,920** |
| Mean / end | 10,125 / 8,744 | 6,801 / 7,005 | 6,778 / 7,060 | 6,509 / 7,268 | 6,538 / 7,322 |
| Seconds over 8,192 | 299 of 367 | 31 of 422 | 26 of 380 | 0 | 0 |
| core-s | 1,285 | 1,511 | 1,430 | 1,165 | 1,099 |
| Road tiles, median / p95 s | 13.6 / 91 | 30.3 / 146 | 23.4 / 133 | 16.5 / 101 | 11.7 / 96 |
| Blocks, median / p95 s | 77 / 110 | 113 / 164 | 120 / 161 | 89 / 109 | 79 / 103 |
| First road / far field s | 107 / 267 | 148 / 354 | 148 / 313 | 112 / 293 | 111 / 277 |
| Map loads | 5,741 | 15,300 | 12,673 | 11,195 | 8,324 |
| of them repeats | not counted | 11,833 | 9,127 | 8,591 | 5,752 |

- "Small, compact" was the first setup that never went over 8 GB, so it was repeated (above).
- **Caps on 11 processes are too small.** The plan itself added up to 8,677 of 8,192. Map layers were read again and again, and
  loading them took 1,258 s of thread time, 86 % of it for roads. Fewer processes leave each one room.
- The no-switches run is from an older commit of the same code (8b4b4e321; the others are dce418236). A repeat on one
  commit is above; its road tiles were faster than in this run (7-9 s).
- The no-switches run also had road processes replaced four times for being over the limit, "capped" once.
- To get two road processes the runs needed a debug switch (`BNGE_ROAD_PROCS_ASIS=1`): `--road-processes 2` is the option's default,
  and the server takes that as "not set" and raises it to 3 on this PC.

Compact text is right for infrastructure layers: 1,513 loads fell to 795, and what they count for from 35,364 MB in total to 3,189.
What is left is mostly `places` (~21 MB a load, in road processes) and roads.

### Output compared

Plans, blocks, road tiles, trees, signs and far tiles were compared by content wherever two runs both made them.

| Runs compared | Records in both | Different |
|---|---|---|
| Off against off (Auto, 3 runs) | 4,791-4,804 | 3-8 |
| `MAP_RELEASE` on against off | 4,788-4,839 | 1-6 |
| All against off, Auto | 4,783-4,830 | 1-3 |
| Capped against no switches, 8 GB | 4,199 | 5 |
| Compact against not, capped | 4,314 | 5 |
| Compact against not, small | 4,502 | 2 |
| Best against no switches, 8 GB | 4,271-4,280 | 6 |
| Best against itself, 8 GB | 4,440-4,463 | 1-6 |

- No switch adds differences beyond what two identical runs show. **Plans were identical everywhere.**
- **The server is not fully repeatable today, without any switch:** 0-4 of ~95 road geometry records and 0-4 of ~500 far textures
  differ between identical runs.
- 8 GB also differs from Auto in one far building record of ~618, without any switch.

### Cache hits by process kind, 8 GB with caps (setup 3) against no caps (setup 1)

MEASURED, one run each, from `BNGE_CACHE_LOG_S=30`. "Held" is the mean per process, MiB. Raw logs, on the test PC: `~/perf/runs/mp-cR81/server.out`
(8 GB), `mp-cOff1` (no caps), `mp-cR8s1` (setup 4). `cachestat.py RUN` prints the full table.

| Process | Cache | Held, no caps | Hit rate | Misses | Held, 8 GB (cap) | Hit rate | Misses |
|---|---|---|---|---|---|---|---|
| road x3 | map layers | 351 | 83 % | 5,308 | 89 (105) | 61 % | 5,584 |
| road | cell archive | 130 | 26 % | 3,516 | 20 (26) | 2 % | 5,170 |
| road | elevation | 129 | 99 % | 495 | 30 (33) | 96 % | 870 |
| road | plan sets | 133 | 99 % | 160 | 33 (44) | 98 % | 250 |
| block x2 | map layers | 356 | 88 % | 802 | 84 (96) | 61 % | 4,321 |
| block | cell archive | 164 | 9 % | 1,163 | 15 (19) | 4 % | 4,785 |
| block | elevation | 244 | 98 % | 1,089 | 33 (37) | 95 % | 4,036 |
| block | plan sets | 82 | 95 % | 73 | 19 (28) | 86 % | 218 |
| far x3-4 | map layers | 282 | 80 % | 1,041 | 77 (96) | 39 % | 2,785 |
| far | cell archive | 97 | 7 % | 882 | 10 (16) | 1 % | 2,288 |
| far | elevation | 227 | 69 % | 1,374 | 46 (47) | 51 % | 1,665 |
| far | photo tiles | 30 | 39 % | 2,224 | 15 (16) | 24 % | 2,753 |
| far building | map layers | 302 | 92 % | 245 | 87 (96) | 60 % | 845 |
| main | map layers | 238 | 82 % | 653 | 65 (96) | 59 % | 1,674 |
| main | elevation | 171 | 90 % | 834 | 17 (24) | 78 % | 1,700 |
| main | photo tiles | 92 | 36 % | 374 | 10 (55) | 25 % | 424 |

- **The cell archive cache hardly ever hits**, even with 164 held (9 %; 26 % at best, in road processes). Most of its
  extra misses at 8 GB follow from map layers that had to be read again.
- **Map layers need room most.** Block processes re-read 5.4 times as many layers with 84 as with 356.
- **Elevation and plan sets stay good when small**: 95-99 % with 30-33 in block and road processes. Far processes read so
  few tiles twice that more room changes little.
- Not all room was used: sea ~0-10 held, main's photos 10 of 55.
- The two runs did not do the same amount of work (setup 3 was behind), so compare rates rather than counts.

## 9. What could come next

By expected saving at the 8 GB peak. All ESTIMATED, none tested.

| Idea | Now | Saving | Work, risk | Output |
|---|---|---|---|---|
| One copy of the elevation tiles, map columns and plan sets for all processes | 6.3 GB of copies at Auto. With the 8 GB caps, at most ~1.5 GB of map layers and ~0.4 GB of the other two in all, part of it copies | 0.5-1 GB at 8 GB, several GB at Auto | High: a shared store, its own clean-up, Windows | Same |
| Main leaves its far restore, sea and vegetation work to a worker | Main at ~1.9 GB, where it needs far less at rest | up to ~0.5-1 GB | Medium: jobs move, their timing changes | Same |
| Smaller peaks in one block build (bus and rail stations) | up to ~1.3 GB on top of one process | up to ~0.5 GB when two builds meet | Medium: work in parts | Same if order is kept |
| Keep only a neighbour cell's crossing rows for road crossings (`gradesep`) | ~90 % of block processes' road loads | little memory, less CPU: 18 CPU-s of road loads in block processes | Low to medium | Same |

**Quickest check for each:** a probed run of the best 8 GB setup. The owner table in section 2 is from before the changes.

## 10. How to rerun the attribution

Do this after every fix. It takes ~7 minutes a run.

1. **Get the probe on your branch:** `git merge perf/mem-probe-fit` (up to date with b1afe7deb). It adds `server/memprobe.py`, a hook in `pools.py` and
   `earthd.py`, and `tools/memprobe_report.py`. Off, it costs one check per job.
2. **Start the server** with `BNGE_MEMPROBE=/an/empty/folder` and `GLIBC_TUNABLES=glibc.mem.decorate_maps=1` (names malloc's
   areas; without it more lands in "unnamed"). Linux only.
3. **Replay the workload.** On the peak, write a label to the file `ask` in that folder: `echo peak > folder/ask`.
   `echo main:early > folder/ask` asks one pool only. Ask again when the server is idle (`echo end > ...`).
4. **Report:** `python tools/memprobe_report.py folder --ask peak`. It prints the split per process, owners, cache sizes,
   copies, holders of dropped layers, and job spikes.
5. **Check it adds up:** "native", "freed" and "unnamed" should be near the table in section 2. A growing "not reached"
   means a new cache has no named owner: add its root in `memprobe.py`.
6. **Do not take timings or headline sizes from a probed run.** Use a run without it. `BNGE_MEMPROBE_LIGHT=1` keeps
   only cheap counters.

A snapshot needs free memory for the forked copies (they share pages, but busy processes unshare them). It takes
~1 minute, so do not ask twice in quick succession.

## Not verified

- **Not run, on purpose:** the map cache's own limit at 96 (`BNGE_MAPDATA_MB`), and other allocators. Freed memory is
  ~6 % of the peak, and a trim after each job is the cheaper answer.
- Not tested in the game. Frame times were not looked at.
- One place, one drive, one PC with 8 threads. A PC with 16 threads starts more processes.
- Windows was not measured.
- No probed run was made with the best setups, so what remains in them is known by process, not by owner.
- The full test suite was not run on the probe branch, nor its settings check (`test_env_keys`).
- The probe was checked on a small made-up process and by its totals, not by unit tests.

## 9. What fills it now

MEASURED 2026-12-24, one probed run of the same cold drive, `--max-ram-gb 8`, every switch of the index on (branch `perf/mem-probe-now`: c4aa996ac and
the probe). 6 processes. Peak 7,141 PSS: 6,176 of own memory and 965 of mapped files. The snapshot, own memory in MiB:

| Owner | Original, Auto (section 2) | Now, 8 GB |
|---|---|---|
| Map layers, with memos and dropped layers | 5,264 | 2,166 |
| Elevation tiles | 2,190 | 16 (now shared mapped files) |
| Cell archive reader (`cip`) | 1,334 | 42 |
| Plan sets and other planner data | 1,616 | 202 (merged sets may now sit in native memory) |
| Sea and lake rasters | 332 | 13 (now mostly mapped files) |
| Ground photo, height chunks, photo tiles | 558 | 244 |
| Native memory in use | 1,363 | 967 |
| Freed, still held by malloc | 1,009 | 296 |
| Everything else | 2,724 | 1,990 |
| **All** | **16,390** | **5,936** |

- The two columns differ in the limit and in the number of processes (11 and 6), not in the switches alone.
- **Map layers are still the largest owner:** 1,135 of the 2,166 is memos worked out from them, 961 the columns, 70 held outside the cache.
- Copies of data another process holds: 525 of 1,618 in blocks of 64 KB or more, down from 6,308 of 9,198. Largest: building columns
  (124) and infrastructure columns (98); only road layers are shared today.
- "Everything else" holds 378 of code and objects with no named owner, ~490 of malloc overhead and unnamed areas, and small owners.
- One place only. The teleport tour, which peaks at 8.7-8.8 GB, was not probed.
