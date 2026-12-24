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
| canopy | Heights of trees for the generated ground photo | **Already shared**: a 4.2 MB mapped file. The cache still counts 6.3 MB a cell. Counting mapped arrays as 0 frees that for nothing |
| buildings | Street widths: walls, already kept on disk. Photo mask: outlines and heights | Possible: outlines and heights only. ~20 MiB in Auto |
| water | Sea and lake rasters (kept), bridge ends | Small already |
| landcover | One byte a pixel, 56 KB a cell | It is the answer already. It only has to stay in the cache |

## Order of work

1. The same 8 GB run with `BNGE_LAZY_TAGS=1` and nothing else changed.
2. Count mapped arrays as 0 in the cap (small, behind a switch).
3. Only then a larger block cache, if its loads are still high.
4. The mapped road layers, if restores still matter after that.

`BNGE_MAP_STATS=1` (`server/layerstats.py`) counts what is missing above: loads, repeats and restores by layer, wall and
CPU time by step, and who asked. With `BNGE_CACHE_LOG_S=30` each process logs its totals so far every 30 s, and once
more at exit if it isn't killed. Decompression and parsing of the cell archive are one native call and stay one step
(`unpack`).
