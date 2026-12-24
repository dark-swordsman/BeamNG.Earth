# Server RAM 04: the maths, algorithms and data types

2026-12-23. Code reading of this branch, plus existing profiles and memory logs. No code was changed and no new server
run was made. Each number is marked:

- **[M]** measured (method given), **[C]** read in the code, **[E]** estimated (arithmetic shown).

## In short

1. **One job's working arrays are not the main problem.** A terrain, photo or sea job needs roughly 50-250 MB [E]. The
   processes hold 1-3 GB each [M]. The likely rest is caches, Python objects and allocator slack, repeated in up to 12
   processes. This split was not measured directly.
2. **Map text is stored about 20 times larger than it needs to be.** One downtown Chicago map cell is a 2.2 MB file and
   about 83 MB in memory. About 95 % of that is padding in fixed-width text columns [M].
3. **Each process keeps up to 256 private elevation tiles of 1 MB** [C]. The packed copy of a tile is 115-175 KB and
   reads back in 0.5-0.7 ms (code comments).
4. **The ground-photo step keeps 56 MB of coordinates per process** that a formula can give row by row [C, E].
5. **The clearest wasted maths** is railway profiles (each point is covered by about 22 overlapping windows [E]), lidar
   (every bridge scans every point of its cell [C]) and airports (every runway is tested against every terrain sample
   [C]). These cost CPU time more than peak RAM.
6. Two memory experiments need no code: `BNGE_DEM_MEM_TILES=64` and `BNGE_MAPDATA_MB=96`. Run them first.

## What the main algorithms do

- **Terrain block.** The game needs a 1024 x 1024 grid of heights, 1 m apart. For each sample the server works out its
  latitude and longitude, reads the elevation there, flattens roads, rails and runways into it, picks a ground material,
  and rounds the height to 16 bits.
- **Grading.** Each road gets a smooth height profile along its line. The ground near it is moved to that profile and
  blended back to the natural ground with a slope.
- **Bridges from lidar.** The server downloads laser-scan points, keeps those near bridges, groups them by height at
  steps along the bridge, and picks the most believable deck height at each step.
- **Rails.** Track is cut into points 2 m apart. A height profile is fitted in a window round each 256 m grid corner.
- **Road tile.** For a 256 m square: roads, junctions, kerbs, rails and buildings become triangle meshes.
- **Far tile.** A coarse terrain grid is simplified into few triangles, and an aerial photo is warped onto it.
- **Ground photo.** Each texel (one pixel of ground texture, 1 m on near blocks) gets a colour from land cover, map
  areas, lines and tree shadows.
- **Sea and lakes.** Water is drawn on a grid of 1088 x 1088 pixels per map cell. Depth grows with distance from shore.

## Method

- Memory per process: `procs.jsonl` of the earlier cold downtown Chicago car drives (PSS: shared pages split between
  the processes using them).
- CPU shares: one earlier py-spy profile, 64,801 samples, Chicago O'Hare start, fork changes 01 and 02 on. It counts
  waiting threads too, so **read the shares as directions, not sizes**. An airport start also overstates airport work.
- Map data: three Chicago cells decoded with the server's own decoder; sizes are the arrays' `nbytes`. "Coded" size is
  the unique UTF-8 values plus one code per row.
- Everything else: code reading and shapes times data types.

## Where the memory sits [M]

| Limit | Peak | Main | Far tile | Block | Road tile | Far building | Late |
|---|---|---|---|---|---|---|---|
| Auto, one run at 234 s | 18.5 GB | 2.5 | 5.0 (4 processes) | 3.6 (2) | 5.3 (3) | 1.0 | 1.05 |
| 8 GB | 14.0 GB | 2.6 | 3.3 (3) | 3.1 (2) | 4.25 (3) | 0.74 | not listed |
| 6 GB | 8.2 GB | 2.6 | 1.1 (1) | 2.1 (1) | 2.4 (2) | not listed | not listed |

- Main barely shrinks with the limit. At 6 GB it is almost a third of the total.
- After a worker drops its caches it falls by 600-880 MB (2,636 to 2,035; 2,009 to 1,131; 2,551 to 1,852).
- The cache drop does not cover everything. No `register_shed` call covers imagery tiles, sea rasters, or genground's
  `_fields_last` and `_far_sq` [C, `grep register_shed`].

## Map features: bytes per feature [M]

Densest cell (the Loop), about 83 MB in all:

| Layer | Features | In memory | Of it text | Text if coded | Bytes per feature |
|---|---|---|---|---|---|
| places | 29,728 | 40.6 MB | 38.8 | 2.55 | ~1,370 |
| infrastructure | 6,568 | 28.4 | 27.7 | 0.76 | ~4,300 |
| roads | 3,959 | 5.7 | 5.0 | 0.76 | ~1,440 |
| land use | not noted | 4.0 | 3.6 | 0.11 | ~3,200-3,560 |
| connectors | 7,086 | 2.2 | 1.8 | 0.49 | ~315 |
| buildings | 1,041 | 1.1 | 0.9 | 0.1 | ~1,060 |

- Cause: `text_column` (mapgeom.py:424) makes a numpy `<U` column. Every row is as wide as the longest value, at 4 bytes
  a character. One long `tags` value makes that column `<U907`: 23.3 MB, 0.26 MB coded.
- Ids are `<U36`, 144 bytes each. A UUID is 16 bytes.
- Coordinates are already packed arrays: about 1.7 MB of the 83 MB. Changing them to smaller types gains little.
- The next two cells hold about 36 MB and 16 MB, so the size depends on the city.
- A decoded road layer after joins is about 2.3 KB per road, plus 35 object columns (1.8 MB for 3,492 roads).
- The cache's size count (`mapdata._nbytes`) takes arrays x 1.5. Projected copies made later are not counted [C].

## Peak bytes by job [E, from shapes read in the code]

### Terrain block, 1024 x 1024 = 1.05 M samples

| Step | Arrays | Size |
|---|---|---|
| Grid | height, lat, lon as float64 | 25 MB |
| Chunk build | (lat, lon) pairs, elevation, projected heights, a chunk copy | +40-50 MB |
| Runway shaping | works inside each runway's box | small |
| Airport smoothing | all samples, about 8 float64 arrays per runway | +70 MB |
| Region lookup | two int64 arrays stacked, then sorted (only across a region edge) | +35-50 MB |
| Materials and masks | one byte a sample, several copies | +5-10 MB |
| Output | 16-bit heights, 8-bit materials | 3 MB |

- Peak: about 100-170 MB. A block of 2 m samples (512 x 512) is a quarter of that.
- Kept afterwards: chunk cache 512 x 128 KB = 64 MB, plus positions 128 x 256 KB = 32 MB, per anchor frame. Two frames
  are kept, so up to 192 MB per block process.

### Ground photo, 1024 texels plus a 128 m margin each side = 1280 x 1280 = 1.64 M texels

| Step | Size |
|---|---|
| lat, lon, mercator x, y as float64, two byte arrays (34 B a texel) | 56 MB, **kept** in `_fields_last` |
| The same again while the square moves | +56 MB |
| `shade()`: tile x, y and code as int64 | +39 MB |
| Area, line and region codes (3 x uint32) | +20 MB |

- Peak: 170 MB or more, before colour buffers.
- Far squares: 640 x 640 is made and 512 x 512 kept, so 36 % of the texels are margin. 32 finished ones are kept
  (32 x 1.57 = 50 MB a process).

### Far tile

- The mesh is small: 33 x 33 heights plus a 65 x 65 reference in the default layout, under 1 MB.
- The memory is the photo. Caps per process: raw tiles about 100 MB, finished JPEGs 160 MB, decoded tiles 74 MB
  (384 x 192 KB). Together up to about 330 MB [C].

### Sea and lakes, 1088 x 1088 = 1.18 M pixels

- Each float32 plane is 4.7 MB and each mask 1.2 MB. With padding stacks the peak is about 50-60 MB.
- Kept rasters are already stored sparsely, which is good. `_pre` is not: 11.8 MB a cell, at most 24 cells, only on
  coasts and only until the sea floor arrives.

### Lidar for bridges

- Points are held as float64 x, y, z plus a class: 25 B a point. The source is about 13 B.
- Steps: whole node decoded, copied, joined (2x), then lat/lon (16 B) and local points (24 B). About 90 B a point at the
  worst moment.
- For 1 M points in a cell that is about 90 MB. Four cells can run at once in the main process. Real point counts were
  not read, so this could be a large or small part of main's peak.

### Road tile and buildings

Not computed step by step. Limits read: 65,535 vertices a building mesh and 4 meshes a tile; 150,000 vertices a rail
tile. At 32-64 B a vertex that is about 8-17 MB for buildings, before Python lists. Road processes hold 1.8-2.0 GB each
[M], so their caches (map layers, facts, specs, road system squares) matter more. **Those caches were not sized.**

## Wasteful computation

- **Rail profiles** (railprofile.py:33-34, 221). Nodes sit every 256 m, and each reads (512 + 2 x 350)² m. Overlap:
  (1212 / 256)² = 22 [E]. Heights are remembered per point, but only when all inputs were complete, and the memory is
  cleared whole at 400,000 points (railways.py:111, 156, 262). `beds` was in 26 % of block-process samples [M,
  inclusive].
- **Lidar decks** (roadz.rs:473). `deck_lidar` loops over all points of the cell for each deck. Work grows as decks x
  points.
- **Lidar mask** (roadz.py:1735-1960). The whole node is decoded and copied into Python, then points far from any
  bridge are dropped.
- **Airport smoothing** (airportsmooth.py:92). `weight` projects every sample for every runway, although it is zero past
  a fixed distance. Its neighbour `runwaygeom.apply` already tests a box first. About 5 % of block samples at an
  airport start [M].
- **Region lookup** (grading.py:8438). `np.unique(axis=0)` sorts up to a million rows to find a few regions. About 2 %
  of block samples [M].
- **Deck reach test** (grading.py, `_near_pack`). Tests every deck in the box against every point.
- **Python loops over features**: `roads._cell_entries` (14 % of road-tile samples, inclusive [M]), building
  `_road_specs` (11 % of far-building samples [M]), `mapcells.cells_near_points` (sets of tuples per point).

Already good, leave alone: binned grading, imagery warp, the class grid cache, `disc_max`, sparse sea rasters. The
runway smoother's dense product is settled in the changes document.

## Finer than needed

- Heights leave as 16-bit steps of 1/1024 to 1/16 m, but are computed in float64. Float32 would halve those arrays. It
  is **not exact**: near 200 m, float32 steps are about 0.015 mm, so a few samples would round to the next step
  (1 mm at the finest). Not visible, but it changes hashes and needs new goldens.
- Elevation tiles are already float32. Storing them as 16-bit would not be exact in general.
- Texel coordinates are float64 because the noise and cell lookups depend on them. Compute them per row instead of
  shrinking the type.

## Python and Rust

- `crate::release` (lib.rs:266) frees Python's lock (the GIL) only above a work threshold. A text scan found 339
  functions that release it and 431 that do not mention it. Most of the second group look small. Not checked one by one.
- `las_decode` releases it for decoding, then copies the points into the output with the lock held.
- Many calls copy into a contiguous float64 array first. These copies are short-lived. None stood out in the profile.

## Ideas, ranked by saving at the peak

Savings are **upper bounds that assume full caches**. They overlap in part, so do not add them up.

| # | Change | Saving at the peak | Effort | Risk | Exact? |
|---|---|---|---|---|---|
| 1 | Keep 64 decoded elevation tiles, not 256 | up to 192 MB x ~11 = 2.1 GB [E] | none to try | more tile reads | yes |
| 2 | Keep map text coded, expand on use; then cut `MEM_MB` | up to ~160 MB x ~8 = 1.3 GB [E] | medium-high | callers expecting arrays | yes |
| 3 | Smaller imagery caches; share finished tiles by file | up to ~200 MB x 4-6 = 0.8-1.2 GB [E] | low to try | more JPEG decoding | yes |
| 4 | Lidar: mask inside Rust, no joined copies | ~50 B a point in main; size unknown | medium | medium | yes, if order is kept |
| 5 | Texel coordinates per row; drop `_fields_last` or keep only the classes | 50-110 MB per process making photos | medium | low | yes |
| 6 | Register imagery, sea and genground caches for the cache drop | up to ~400 MB per process that sheds | low | slower after a drop | yes |
| 7 | One shared, mapped airport table | ~36 MB x 11 = 0.3-0.4 GB (load cost measured) | medium | low | yes |
| 8 | Chunk cache: positions recomputed, one frame kept | up to ~130 MB x 2 | low | slower after a frame move | yes |
| 9 | Rail heights: drop the oldest half, not all; keep incomplete reads with their fault | CPU | medium | stale heights if done wrong | yes |
| 10 | One point grid per lidar cell for all decks | CPU | medium | low | yes, points are sorted later |
| 11 | Box test before airport smoothing | CPU, ~70 MB for a moment | low | low | yes |
| 12 | Region lookup by small codes, not a sort | CPU, ~35 MB for a moment | low | low | yes |

Basis for 2: a 300 MB budget counts arrays x 1.5, so it holds about 200 MB. At 5x smaller that is about 40 MB.

### Quickest test for each

1. `BNGE_DEM_MEM_TILES=64` on the same cold drive. Compare peak PSS, CPU-seconds and time until the world is ready.
   `BNGE_DEM_MIRROR_ZSTD=0` tests shared pages instead, but writes far more to disk.
2. `BNGE_MAPDATA_MB=96` on the same drive. If the peak does not fall, the caches are not full and coding the text gains
   little. If it falls but CPU rises, coding is worth building. First step: only `infrastructure.tags` and `places`.
   Numpy's variable-width `StringDType` may be a short cut; test it on speed and on code that checks the type.
3. Lower `MEM_FINISHED_MB`, `MEM_DECODED` and `MEM_TILES` to the small-machine values in a scratch copy.
4. Log points decoded, points kept and bytes per `_read`. Stop if a cell stays under about 200,000 points.
5. Time per-row coordinates against the kept arrays for one photo, and compare output bytes.
6. Log each cache's bytes at a drop.
7. Compare private memory of a worker before and after loading a mapped table.
8. Count position hits in the chunk cache during a drive.
9. Count heights asked, remembered, refused as incomplete, and lost to a clear. This shows which cause matters.
10. Time all decks of one saved cell both ways, and compare the profiles bit for bit.
11. Same for one airport block; compare the heights bit for bit.
12. Same, with points across a region edge.

## Not verified

- How full any cache is at the peak. This decides whether ideas 1-3 are worth hundreds of MB or gigabytes. A size log
  per cache at the peak is the most useful next measurement.
- Allocator slack: memory freed by Python but not returned to the system.
- Real lidar point counts, road-tile caches, and the peak of road and building jobs.
- Whether every user of a text column would accept coded columns.
- No idea here was built, timed or tested in game.
