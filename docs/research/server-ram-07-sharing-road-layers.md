# Sharing the road layers between processes (design, on hold), and what the block workers reload

2026-12-23. Status: **not built.** The numbers below say other things come first.

- MEASURED: from run logs, probes and stored files of cold downtown drives (i7-7700K, 8 threads; one run each).
- CODE-READ: from the source, not run.
- ESTIMATED: worked out, not measured.

## Why it is on hold

MEASURED, from the end-of-run probes:

| | Auto, caps off | 8 GB, caps on |
|---|---|---|
| Layer loads | 8,119 | 14,578 |
| Road layers restored from disk | 1,066 | 3,296 |
| Everything else made (first-time roads, all other layers) | 7,075 | 11,301 |
| Getting the arrays (download, read, decompress, parse) | 99 s | 267 s |
| Decode after that | 312 s | 1,049 s |
| Block workers' loads | 802 | 4,321 |
| Block workers' decode | 99 s | 511 s |
| Whole server CPU | 1,231 core-s | 1,520 core-s |

- The seconds are wall time summed over threads. They grew by 905, the whole server's CPU by 289 core-s. So at most a
  third of the growth is CPU; the rest is waiting (a core, Python's lock, disk, network).
- Restored roads are 2,230 of the 6,459 extra loads. At the 45 ms a restore took in an older traced run they are
  about 150 s of the 1,049 (ESTIMATED).
- The other 4,226 are probably mostly other layers, since a stored road layer is normally restored (inferred).
- Processes waiting for the same layer isn't the cause. In one process 94 of 14,578 loads joined another; between
  processes a finished road layer has no lock at all (CODE-READ).

## What a finished road layer holds

MEASURED on the 328 stored cells of the 8 GB run: 327 MB raw (median 0.3 MB a cell, largest 6.6), 85 MB compressed.
Padded text is 72% of the raw bytes. Arrays over 64 KB hold 241 MB.

- **Can be mapped as they are:** ids, kinds, offsets, both coordinate arrays, own / clipped, every fixed-width
  attribute, every rule column. Arrays under 64 KB are better copied, as the raw mirror does.
- **Stay private:** the joined tag columns, the lane parts, the state (`roadlayercache.STATE`) and the memos. The
  columns' pointers are 45 MB and their values 12 MB as JSON over all cells; as Python objects 0.2-0.4 MB a cell
  (ESTIMATED). The memos held about 1,036 MiB in an Auto run, and sharing doesn't touch them.
- **Writes in place:** none found on a finished layer, by grep and by a syntax scan that follows local names. The scan
  can't follow an array passed to another function. `oneway_joins` writes in place, but while the layer is made and on
  a copy. Later joins (`drivetags`) replace whole columns.

## The design

- **File:** the `.dec` folder holds the arrays uncompressed at 64-byte offsets (`mapdata._pack` / `_unpack`) instead of
  `roads.zst`. The marker keeps the table, object columns and state.
- **Mapping:** read-only, so a missed writer fails in a test. ACCESS_COPY is the way back, but on Windows it should
  charge the whole size to the commit limit.
- **Key:** today's key line and neighbour stamps, with `FORMAT` raised.
- **Mirror rules:** the new file name goes into the path grammar, `WRITE_NAMES`, the eviction and the size count.
- **First write:** no compression, still on the writer thread. 327 MB instead of 85 for this route. The mirror goes
  from about 300 to 540 MB of its 2,048 MB cap.
- **Windows (CODE-READ):** files are opened with delete sharing. If a mapped folder can't be replaced, the old one
  stays and the new one is dropped; the pruner tries again later.
- **Accounting:** `mapdata._nbytes` has to count mapped arrays as 0, or the cap gains nothing.

## Options at 8 GB (savings ESTIMATED)

| Option | Memory | Time |
|---|---|---|
| Map the road layers | 150-250 MiB if the caps shrink to match, none if they stay | up to ~150 s of 1,049 |
| One maker per cell | about none | small: an older trace made 655 road layers for 341 cells, ~20 ms CPU each, so ~6 core-s |
| Both | as the first | slightly more than the first |
| Block workers' map cache 96 to 192 MB | costs ~190 MiB | not known; see below |

A run with 112 MB for each block worker had 3,108 block loads instead of 4,321, and 309 s of decode instead of 511.
It also had fewer far workers and larger road caches, so the cache size isn't proven as the cause.

## What a block worker reloads besides roads

No 8 GB run counted loads by layer. MEASURED in an Auto trace, both block workers together:

| Layer | Loads | Repeats |
|---|---|---|
| roads | 602 | 195 |
| buildings | 117 | 20 |
| landcover | 72 | 12 |
| water | 36 | 10 |
| canopy | 28 | 4 |
| infrastructure | 25 | 10 |
| land_use | 18 | 9 |

What fills the cache is not what is loaded most. MEASURED in one block worker (MiB held, columns only):

| | Auto | `--max-ram-gb 8`, before the caps |
|---|---|---|
| roads | 108 | 122 |
| **infrastructure** | **91** | **71** |
| buildings | 20 | 5 |
| land_use | 19 | 15 |
| landcover, water | 1 | 1 |

By their array counts the infrastructure rows are 3 cells and 2 cells (inferred). Nearly all of it is the padded `tags`
column. The cache counts a layer at 1.5 times its arrays (`_nbytes`), so **one downtown infrastructure cell counts
about 45-53 MB of a block worker's 96 MB cap.** Two of them push everything else out. That fits the block workers'
fivefold loads, but it isn't proven: the 8 GB runs with caps have no such snapshot, and `BNGE_LAZY_TAGS` wasn't in
their build.

Does a block worker need the whole layer? CODE-READ, the main readers only:

| Layer | What it is read for | Something smaller? |
|---|---|---|
| infrastructure | Paint: outlines, class, surface of lots, yards and squares. Bridges and road tile props: tags of a few rows | **Yes.** `BNGE_LAZY_TAGS=1` keeps every reader and drops the padding |
| land_use | Paint: outlines, class, subtype, surface; a square's own tags | The same switch |
| canopy | Heights of trees for the generated ground photo | **Already shared**: a 4.2 MB mapped file. The cache still counts 6.3 MB a cell. `BNGE_MAP_MAPPED_FREE=1` counts it 0 (below) |
| buildings | Street widths: walls, already kept on disk. Photo mask: outlines and heights | Possible: outlines and heights only. ~20 MiB in Auto |
| water | Sea and lake rasters (kept), bridge ends | Small already |
| landcover | One byte a pixel, 56 KB a cell | It is the answer already. It only has to stay in the cache |

## Mapped arrays in the cap (`BNGE_MAP_MAPPED_FREE=1`, off by default)

- **What counts 0:** an array the kept layer still holds as a view of a mirror file's read-only mapping. Only mappings
  `mapdata._unpack` made are recognised, so memory without a file behind it, a copy or a small array counts as before.
  With the cell archive on, that is the canopy.
- **Reclaimable:** the pages are clean and belong to the file, so the system can drop them without writing anything. On
  Windows a read-only file mapping takes no commit charge (from the documentation, not tested there). The server's own
  limit is measured in private memory, which never had these pages. A process's working set or RSS still shows them.
- **Its own bound:** at most 64 such layers and 256 MB of mappings in a process, least recently used first. Each
  mapping keeps one descriptor on Linux and two handles on Windows; the start raises Linux's limit to 65,536 where the
  hard limit allows it.

## Is the 1.5 factor right?

No, with or without lazy tags. MEASURED on seven of the run's cells (MB, all seven together; roads before their joins):

| Layer | Counted (1.5x) | Really held | Counted / held |
|---|---|---|---|
| infrastructure, padded tags | 74.2 | 50.1 | 1.48 |
| infrastructure, lazy tags | 15.4 | 10.9 | 1.41 |
| land_use, lazy tags | 3.5 | 2.9 | 1.20 |
| buildings | 22.8 | 17.1 | 1.34 |
| roads | 22.0 | 15.6 | 1.41 |

The largest infrastructure cell counts 43.6 MB padded and 8.3 MB lean. The arrays plus the local coordinates
(`f.en`) come within 1% of what these layers hold. The 1.5 also stands in for memos, which are measured only where
`maprelease` counts them (on with a cap). So the honest size fits capped processes; it isn't built. It would let the
same cap keep about 40% more, and real memory would rise with it.

## Order of work

1. The same 8 GB run with `BNGE_LAZY_TAGS=1` and nothing else changed.
2. The same run with `BNGE_MAP_MAPPED_FREE=1` as well.
3. Only then a larger block cache, if its loads are still high.
4. The mapped road layers, if restores still matter after that.

`BNGE_MAP_STATS=1` (`server/layerstats.py`) counts what is missing above: loads, repeats and restores by layer, wall and
CPU time by step, and who asked. With `BNGE_CACHE_LOG_S=30` each process logs its totals so far every 30 s, and once
more at exit if it isn't killed. Decompression and parsing of the cell archive are one native call and stay one step
(`unpack`).

## Why road layers are made again at repeats (`BNGE_ROADS_SPLIT_KEPT=1`, off by default)

After its first load a road layer should come back from disk (`roadlayercache`) without the OSM, lane section and
rounding steps. MEASURED with the counters on four 8 GB runs, one each:

| Run | Road loads | Repeats | Restored | Made | Wall / CPU of all loads |
|---|---|---|---|---|---|
| 8 GB | 6,294 | 5,225 | 3,272 | 3,022 | 1,076 / 408 s |
| 8 GB, lazy tags | 4,827 | 3,727 | 2,731 | 2,096 | 845 / 278 s |
| small layout | 3,151 | 2,238 | 1,654 | 1,497 | 432 / 167 s |
| small layout, lazy tags | 2,261 | 1,413 | 1,299 | 962 | 313 / 107 s |

The restored share stayed the same to the end of the runs, when no new cells were being added. So some cells never got
onto the disk.

**The cause** (CODE-READ, then reproduced on the runs' cells): a cell with a merged highway gets its lane sections split
out (`lanesections.split`). The split makes a new layer and leaves one mark behind on purpose, `_osm_built`, the build of
the OSM road tags. `_dec_store` refuses a layer without that mark. So **every split cell is made again at every load, in
every process, on every run, with or without a RAM limit**. No message says so.

The mark was left out because the neighbour cells a split reads "are not checked for their joins yet"
(`tests/test_split_keeps_built.py`). They are checked now: the neighbour's OSM and lane tags have to be of the same
builds, a stand-in or an incomplete read blocks the store, and the neighbours' stamps are checked at every restore.

**The switch** hands `_dec_store` the build the join gave. The layer itself is unchanged, without the mark, whether made or
restored. `BNGE_MAP_STATS=1` now ends its line with the reasons a layer was not kept ("roads not kept: split 12, ...").

MEASURED on a small sample (14 cells the lazy-tags run had read but never kept; Ryzen 7 5700X3D, two threads): 4 were
split cells. With the switch all 4 were kept, and the restored layers matched the made ones byte for byte, state
included. The four took 0.71 s wall / 0.34 s CPU to make and 0.03 / 0.02 s to restore. The 10 others were kept
without the switch too; why the run hadn't kept them isn't known (it may only have read them as neighbours).

Not measured yet: how many of the runs' made loads were split cells, the full set of cells, and a whole run with the
switch on. The new reason count answers the first.

Not done: products that ask for the mark themselves (`roads_complete`: the lane graphs of `roadsurf3`) still skip split
cells.

## Places: only the bus stations' rows (`BNGE_PLACES_BUS=1`, off by default)

One reader still loaded the whole places layer: the bus stations' layout, ~21 MB counted per load, 257 loads in one run.
Its Rust code uses only rows whose taxonomy is `bus_station`. Those rows are now cut from the decode that already makes the
slim places for gas stations and chargers, and are kept with them. They count in the slim places' own 32 MB. Tested on a made-up
station set only (the same stations either way); not yet on real cells, and the saving in a run isn't measured.

## Neighbour cells read again for the same answers (`BNGE_NEAR_KEPT=1`, off by default)

MEASURED (one 8 GB run, hand layout, split layers kept and the bus stations' places on): the two block workers loaded
548 road layers, 152 of them repeats, 69 s wall / 18 s CPU. In the one worker split up, 216 of about 240 loads were asked
through `gradesep`'s neighbour loader.

**The crossing rows are not the thing to keep** (CODE-READ). They are read only by `gradesep._spans`, for cells with a short
tunnel, and its result is already shared between copies of a layer. The same loader serves other readers, whose answers
live only on the layer object and are lost when it is evicted:

- a road's bridge and tunnel ranges, taken from the copy in its home cell (`roads.level_ranges`, `_level_lists`);
- the lane counts solved over nine cells (`_lane_flow_local`, `_lane_flow_home`);
- which small road classes are mostly unpaved nearby (`regional_unpaved`).

**The switch** (`server/nearkept.py`) keeps those three answers per cell, by the layer's id: cell, map release and tag
builds. A reloaded layer takes them and reads no neighbour. An answer made with a fault, a stand-in, or a short or expiring
input isn't kept. Ranges made without the lidar are kept only inside a run, and still say so to each reader. At most
8 MB a process, least recently used out, counted in the map data's memory cap.

Size, MEASURED on made-up towns, not real cells: about 12 KB counted for a cell of 99 roads and 117 KB for one of 1,159,
mostly lane counts. Where a cell has fewer counted roads than these towns it is less.

Tests compare every answer with the switch off and on (made-up towns, each layer decoded afresh at each use), and with
another release. Not measured: real cells, a run, or time saved. **The most it can save directly is the repeats, 152 of
548 loads**; first loads in a process stay. Which reader asks most isn't known either: the counters named only the loader's
pool thread. With `BNGE_MAP_STATS=1` they now name the reader behind it. If first loads turn out to matter more, the
same answers could be shared between processes on disk; that isn't built.
