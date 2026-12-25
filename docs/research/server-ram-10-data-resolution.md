# Can the data be kept at a lower quality to save memory?

2026-12-24. **Short answer: it can be done, but it saves almost nothing on the server now.** Halving the elevation and the ground grid together saved
about 3 % CPU, 2 % disk and no memory worth naming. Storing the same data in smaller number formats saves more and loses nothing.

## What has a resolution at all

| Data | Points today | Size in a cold Chicago drive |
|---|---|---|
| Elevation | 0.9 m (zoom 16) | 1.5 GB on disk, ~94 MB mapped in memory |
| Ground grid sent to the game | 1 m (2 m is an existing setting) | made on demand |
| Ground photo | 1024 to 4096 px (existing setting) | 29 MB on disk |
| Tree height map, snow, sea, gravity | fixed | 0.1 to 0.3 GB on disk each |
| Map: roads, buildings, land use | **none**: shapes, names and ids | ~2.2 GB of the 7.1 GB in memory |

Most of the memory is map data, which has no resolution to lower. Thinning its shapes doesn't help either: in the infrastructure layer the coordinates are
0.7 MB of 37 MB, and allowing 0.5 m of error keeps 71 % of the points (land use: 1.0 of 10 MB, 76 %). Roads and buildings were not checked.

## What lower elevation costs in accuracy

60 random tiles an area, averaged down and interpolated back (`resolution_dem.py`, not in the repo):

| Area | Half: typical / 95 % / worst | Quarter: typical / 95 % / worst |
|---|---|---|
| Chicago | 0.7 cm / 4 cm / 1.6 m | 1.3 cm / 10 cm / 3.5 m |
| Denver | 0.9 cm / 4 cm / 1.9 m | 1.6 cm / 10 cm / 4.6 m |
| Rocky Mountains | 1.4 cm / 7 cm / 5.0 m | 3.4 cm / 19 cm / 12.0 m |
| Utah canyons | 1.2 cm / 8 cm / 5.5 m | 2.4 cm / 24 cm / 13.1 m |

Choosing the size tile by tile, so that 99 % of a tile stays within a set error, beats halving everything: 10 cm keeps 37-65 % of the data, 25 cm 10-29 %,
50 cm 3-13 %.

## What it saves in a real run

Cold Chicago replay without the game, 300 s, i7-7700K, 8 GB limit, all our switches, 1 run each (differences of 1-2 % are noise):

| Setting | CPU | Peak memory | Cache on disk |
|---|---|---|---|
| Full | 622 core-s | 6.86 GB | 4.01 GB |
| 2 m ground grid (existing setting) | 606 (-3 %) | 6.81 GB | 4.00 GB |
| 2 m grid + elevation at zoom 15 | 604 (-3 %) | 6.79 GB | 3.94 GB |
| Elevation at zoom 14 (quarter), 1 m grid | 624 (same) | 6.91 GB | 3.89 GB |

- An older version of our code, before many of the speed-ups, gained 6-7 % from the same settings: the work they save has since become cheap.
- `BNE_DEM_ZOOM=15` does not lower everything: with it, 370 of 922 finest tiles were still read by other parts.
- Not measured: the game's own frame time and graphics memory, where the 2 m grid may matter more.

## Proposal

1. **No new quality setting for the server.** The gain is too small for what it changes: elevation shapes the roads and the ground the car drives on, belongs in
   every cache key, and players in one BeamMP session would need the same value.
2. If one is ever wanted (small disks, slow lines): notches by **allowed error** (none, 10 cm, 25 cm, 50 cm), tile by tile, never coarser than ~4 m,
   not plain halving.
3. **Smaller formats instead, no loss:**
   - Elevation: 122 of 160 sampled decoded tiles fit exactly in 16 bits instead of 32. The rest keep 32. That is up to ~0.35 GB of the ~0.95 GB shared folder.
   - Map text: ~300 MB of arrays use 4 bytes a letter; 1 byte is enough for plain letters. Up to ~220 MB of memory.
