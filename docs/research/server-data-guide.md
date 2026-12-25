# Guide: the data the server keeps, and how else it could be kept

For dark, to dig through. 2026-12-24. Numbers are from one memory scan (cold Chicago drive, all our switches, 8 GB limit, 6 processes) and from small
tests on saved Chicago data. **Measured** and **estimated** are marked. What has been built since is marked, and listed in section 5.1.

## In one minute

- The server holds the world as **tables of map features** (roads, buildings, ...), plus **lookup tables worked out from them**. Pictures and heights are
  now a small part.
- It holds them in **25.8 million small Python objects** and in **text padded to the longest value**. Both are wasteful, and Python objects
  can't be shared, so each of the 6 processes has its own copy.
- The best change isn't lossy compression. It's **the same data in plain number tables**: 10 to 50 times smaller in the parts tested, quicker to read, and
  shareable between processes.
- My estimate if all of it is done: **1.0 to 1.3 GB less** of today's ~7 GB.

## 1. What happens to the data

```text
 download            decode                 work out                    build                     send
 map tiles    -->    feature tables   -->   lookup tables ("memos") --> road plans (heights) -->  ground, roads,
 elevation           per ~1.8 km cell       kept on the same cell       per cell                  buildings, trees
 photos
                     every process that needs the cell does this again, or reads a shared file (roads and elevation, our switches)
```

| Process | Count | Job |
|---|---|---|
| main | 1 | follows the player, decides what to build, sends it to the game |
| block | 2 | the ground around the car, and the road plans |
| road tile | 2 | roads, signs, buildings, trees |
| far tile | 1 | everything out to the horizon |

They are separate processes because much of the code can't run in parallel inside one Python process. That is also why the same cell sits in memory
several times.

## 2. What is held, by purpose (measured)

5,936 MB of own memory at the snapshot. 3,948 MB of it could be tied to an owner:

| MB | Of it Python objects | What | What it is for | Where to look |
|---|---|---|---|---|
| 691 | 560 | **Tables worked out from roads** | width, lanes, bridges, signs, speed limits of each road, so tiles don't work them out again | [roads.py](../../server/roads.py), `feats.__dict__["_..."]` |
| 591 | 293 | **Roads**, as decoded | the map itself | [mapgeom.py](../../server/mapgeom.py) `Features`, [mapdata.py](../../server/mapdata.py) |
| 441 | 0 | **Buildings, infrastructure, land use** | the same for other layers; 242 MB of it is text | the same |
| 378 | 255 | Many small things | code, libraries, small caches | |
| 344 | 232 | **Road planner** | height of each road, tunnels, bridges | [grading.py](../../server/grading.py) `_Planner`, `Plan` |
| 231 | 0 | **Ground grids** | position and land type per metre of the last block (159), height pieces of recent blocks (71) | [genground.py](../../server/genground.py) `_fields_last`, [heightmap.py](../../server/heightmap.py) `ChunkCache` |
| 227 | 33 | Caches that can be emptied on demand | decoded pieces, download parts | `register_shed` in [budget.py](../../server/budget.py) |
| 206 | 0 | **Coordinates again** | the same points in metres around the player | `xy_in` in [mapgeom.py](../../server/mapgeom.py) |
| 133 | 6 | Snow and climate | snow cover, tree types | [snowcover.py](../../server/snowcover.py), [climate.py](../../server/climate.py) |
| 132 | 44 | Source readers | which part of a download holds which place | [cip.py](../../server/cip.py), [osmtags.py](../../server/osmtags.py) |
| **128** | 128 | **Which roads meet at a point** (two tables) | joining road ends smoothly | `_end_index`, `_end_nodes` in [roads.py](../../server/roads.py) |
| 116 | 22 | Main's own state | recent photos, send queue | [earthd.py](../../server/earthd.py) |
| 114 | 92 | Sign and route sources | highway signs, route shields | [routerepeaters.py](../../server/routerepeaters.py) |
| 110 | 94 | Tables on other layers | bus stops, fences | [busstations.py](../../server/busstations.py) |
| 106 | 26 | The rest | | |

The other ~2,000 MB is Python itself, libraries, memory inside native code, and freed memory not given back yet.

## 3. Why it is bigger than it needs to be

**Padded text.** numpy gives every row the width of the longest value, 4 bytes a letter. Junction ids, a list of which junctions a road touches, are 31 % of
a whole road layer: 144 bytes and more for an id that is really 16.

**Python objects.** A number in a table is 4 or 8 bytes. As a Python object it is 24 to 32, plus 8 to point to it, plus the list or dictionary around it. Python also writes
into each object whenever it is used, so processes can't share them.

**The same thing twice.** `_end_index` and `_end_nodes` hold the same road ends. A point's coordinates are kept as degrees, as metres in the cell, as metres
around the player (up to two frames) and as positions from the Earth's centre: up to 88 bytes a point.

## 4. Other layouts, tested on saved data (measured)

| Data | Now | Other layout | New size | Speed | Loss |
|---|---|---|---|---|---|
| All text of 6 road layers | 28.4 MB | each different text once, a small number per row | **2.9 MB** | finding all of a class 25 -> 1.1 µs; reading one value 0.24 -> 0.08 µs | none |
| Infrastructure, 10 cells | 44.6 MB | the same | **3.3 MB** | converting takes 0.05 s | none |
| Land use, 9 cells | 11.9 MB | the same | **2.7 MB** | | none |
| Road ends, 6 layers | 22 MB, two tables | one sorted number table | **0.4 MB** | made in 0.5 ms, not 15; looking up many at once 28 ns each, not 67 | none (same answers checked) |
| Road specs (width, lanes, ...) | 3.2 MB | each different one once (7,245 of 17,617 differ) | ~1.3 MB | not tested | none |
| Elevation tiles | 32 bits a point | 16 bits where exact (122 of 160 tiles) | half | not tested | none |
| Points, degrees | 64 bits | 32 bits | half | | up to 6 mm |

The infrastructure row is without our `BNGE_LAZY_TAGS`, which already does this for one column. **So the tool exists**:
[tagcolumn.py](../../server/tagcolumn.py). It acts like the old array, so code that reads it needn't change.

## 5. Options, from small to deep

Savings are **estimated** from the scan and section 4, for the whole server. They overlap a little.

| # | Change | Saves | Effort | Risk |
|---|---|---|---|---|
| A | **Compact text for every text column**, roads' shared file included (**built 2026-12-25**, `BNGE_TEXT_CODES`, `server/textcodes.py`, `native/earthfast/src/textrows.rs`) | ~300 MB | small: widen `tagcolumn.py` | code that wants the real array makes a big copy; those places must be found |
| B | **One table for road ends** (**built 2026-12-25**, `BNGE_ROAD_ENDS`, `native/earthfast/src/roadends.rs`) | ~125 MB | small: 7 places use them | low |
| C | Climate grid shared, not once per process | ~30 MB | tiny | low |
| D | Ground grids dropped when idle, positions worked out again (**positions built 2026-12-25**, `BNGE_GRID_AGAIN`) | 50-100 MB | small | some CPU |
| E | Fewer copies of coordinates (**partly built**, `BNGE_LAYER_KEPT`) | ~100 MB | small | ~0.8 ms a cell to redo |
| F | **Worked-out road tables as number tables**, kept in the shared file with the roads (**started**: lane parts, `BNGE_LANE_ARRAYS`) | 400-500 MB, and CPU: made once, not in each process | **large**: ~20 tables, one at a time | medium: each needs an identical-output test |
| G | Planner tables the same way | ~150 MB | large | medium |
| H | **One map store**: each cell one file with features, text, lookups and worked-out tables; processes only map it | what A, B, F and G leave, plus faster start and teleport | the end point of A, B, F | needs a format version and clean-up rules |
| I | More work inside native code, in threads instead of processes | up to ~100 MB per process less, and its copies | very large | upstream tried one process: 10 of 17 blocks were late |

**My recommendation: A and B first**, then C to E, then F one table at a time, biggest first. Each step is useful alone, and together they lead to H without a big rewrite.
I wouldn't start I.

### 5.1 Built 2026-12-25

Measured on the recorded Chicago jobs, one road process and one block process, every output identical. "Held" is own memory after the last job.

| Step | Road process | Block process |
|---|---|---|
| A, text | 76-92 MB less | 76-92 MB less |
| B, road ends | peak 1,392 -> 1,329 MB | peak 1,033 -> 1,017 MB |
| Adopt the shared file, keep cheap tables on 12 layers, empty columns | held 1,087 -> 914 MB, peak 1,357 -> 1,246 | held 669 -> 586, peak 998 -> 983 |
| Lane parts, raw road pieces dropped, ground positions | held 914 -> 879 MB, peak 1,323 -> 1,294 | held 580 -> 576, peak 1,006 -> 924 |

(Each row was measured against the row before it, in its own session, so the starting numbers differ a little.)

**Whole runs, cold Chicago at an 8 GB limit** (LAN test PC, i7-7700K, fixed 300 s, no errors in any run). Memory is the sum over all server processes.

| Switches | Peak MB | Mean MB | CPU core-s |
|---|---|---|---|
| The 68 older ones (2 runs) | 6,943 / 6,861 | 5,346 / 5,279 | 628 / 630 |
| + the first 8 of today (2 runs) | 6,707 / 6,398 | 4,929 / 4,806 | 639 / 634 |
| + the next 7, limits not all in yet (1 run) | 6,135 | 4,607 | 635 |
| + the other limits (1 run) | 6,020 | 4,548 | 640 |
| + slim station rows, id and range rows (2 runs, with a memory probe on, which adds to peak and CPU) | 6,228 / 6,395 | 4,331 / 4,405 | 663 / 665 |
| + graphics driver's small blocks, longer table limits (2 runs) | 5,416 / 5,263 | 4,134 / 4,019 | 627 / 637 |
| + chain ends sorted, photo painted in place, rows in lists, leaf table and runways mapped, snow ground dropped (2 runs) | 5,220 / 5,176 | 4,033 / 3,974 | 643 / 627 |
| + speed sign rows, plans at 24 MB, results let go (2 runs) | 5,270 / 5,186 | 3,971 / 3,912 | 636 / 644 |
| + finished photos and tree grids small (2 runs) | 4,923 / 5,226 | 3,810 / 3,932 | 641 / 646 |
| + ground photo with small working grids (2 runs) | 5,153 / 5,088 | 3,796 / 3,875 | 642 / 630 |
| + ground photo positions in strips (2 runs) | 5,217 / 5,165 | 3,930 / 3,875 | 641 / 640 |
| + season colours by rows, everything on (1 run) | 4,907 | 3,739 | 632 |

Two runs with the same switches differ by up to 300 MB at the peak and 120 MB in the mean, so neighbouring rows are often too close to tell apart. The last four steps
together took about 100 MB off the mean, no more than that noise; at the peak they show nothing.

**What is left at the peak** (one run of the "speed sign rows" step, 5,261 MB): main process 1,266 MB, two block processes 909 and 1,002, two road processes
820 and 758, far tiles 504. 790 MB of the total is files mapped from disk. A recording of the large memory blocks, two steps later, shows no large leftover data in any
of them: what is big is working memory of jobs running at that moment (photo canvases, colour and height grids), 180-370 MB a process. The rest is many
small Python objects, the interpreter and its libraries, once per process. So the next large step would be fewer processes, not smaller tables.

**The same at lower limits** (all of the above on, one run each). 5 GB ends up using the same memory as 6: that is what this set of processes needs.

| Limit | Peak MB | Mean MB | CPU core-s | 10th ground photo ready after |
|---|---|---|---|---|
| 8 GB (row "graphics driver's small blocks") | 5,416 / 5,263 | 4,134 / 4,019 | 627 / 637 | 70-71 s |
| 6 GB, `BNGE_WORK_MB=main:1000,block:750,road:600,far:350` | 4,547 | 3,332 | 731 | 83 s |
| 5 GB, `BNGE_WORK_MB=main:900,block:700,road:550,far:330` | 4,535 | 3,404 | 750 | 86 s |
| 6 GB as above, with `BNGE_TASKS_PER_CHILD=0` and the newest four switches | 4,724 | 3,562 | 621 | 83 s |

The 68 older switches at 8 GB: 74-79 s. At 6 GB and less the server runs one block process, not two, so the world is ready ~12 s later. The extra ~110 core-s
came from a rule that replaces each road process after 40 jobs: each new one reads its map cells again. It was written when those processes
grew to 1.6 GB; ours stay near 0.8 in these 5-minute runs. **Over several cities they do grow**, to 1.2-1.4 GB each
([recordings](recordings-2026-12-25.md)); why is being measured.

**What the first scan missed.** It counted Python objects and arrays. Memory held inside our native code didn't show, and was part of the 2,000 MB "other".
A profile of the memory allocator (jemalloc's, by function) names it: text buffers with spare room, and road pieces in
[cip.py](../../server/cip.py) kept after their layer was made. Fixing both was a large part of the fall in the table above: native memory in use fell from 680 to 484 MB in a
road process and from 487 to 281 MB in a block process, all of the steps together. [heldscan.py](../../tools/heldscan.py) shows Python's side by owner.

### Where loss would be fine, and where not

- **Fine:** points for searching only (32-bit metres), snow, climate, photos.
- **Not fine:** heights and road lines that shape the ground. Two players must get the same world, and the project requires identical output on every PC.
- **Little to win:** lower resolution, see [server-ram-10](server-ram-10-data-resolution.md).

### Looked at, not worth it

- **A spatial index** (a tree to find roads near a tile). Testing every road's box in the largest cell takes 16 µs for 3,974 roads. An index can't gain anything you would notice.
- **A database** (SQLite, DuckDB) as the store: mapping a file is quicker than asking a database for each row, and the work is on whole cells.
- **numpy's own variable text type**: small, but slower to search (41 µs against 1.1) and can't be shared by mapping a file.
- **Road tag columns as a small code a row** (they are nearly empty, but not wholly): built and tested on the recorded Chicago jobs, 0 MB less in a road process
  and 4 in a block process. Taken out again.
- **Turning off the system's huge memory pages** for the workers: at most 20 MB less in a process, for 2-5 % more CPU.
- **The climate map in each process** (6 MB, six times): could be one mapped file; not done, under 1 % of the total.
- **Compressing tables in memory**: each read would unpack them. Section 4 gets most of the gain without that.

## 6. If you want to dig

1. Open [mapgeom.py](../../server/mapgeom.py), lines 1-110: how one cell is stored. Most of the rest builds on it.
2. Search [roads.py](../../server/roads.py) for `feats.__dict__`. Each hit is a table that lives as long as its cell.
3. Read [tagcolumn.py](../../server/tagcolumn.py) (short): what change A would look like everywhere.
4. For each table ask: who reads it? Is it needed after the tile is built? Could it be a number table?

**Questions where your view helps:**
- ~~Is ~7 GB good enough?~~ Answered: no, as low as it realistically goes. 8 GB is a ceiling, not the target.
- F is the big one: about 20 changes to review by hand later. Worth that for 400-500 MB, or stop after E?
- Should the store (H) be offered to upstream as a design idea instead of finished code?

## 7. Not checked

- Buildings' text was not tested (its cells aren't in the saved data); in the scan its text columns were a large part of 229 MB.
- One scan, one place, one drive. Other places have other mixes.
- Section 5's savings are estimates until each change is built and measured.
