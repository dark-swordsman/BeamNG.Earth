# Server CPU 04: the main process

2026-12-24, branch `perf/main-cpu`. Scope: `server/earthd.py` and the threads it runs. Not the worker processes, not the ground planning.

**In short:** the main process used about 109 CPU-s in the profiled drive, not the ~233 the profile seemed to show. Five new switches save
an estimated 13-14 of those (about 2 % of the whole server's 726). All give the same output, all are off by default, and none has been in a
whole replay or in the game yet. No single large waste is left here: the rest is work that is needed once.

How to read the numbers:
- **Profiled drive**: cold downtown Chicago replay without the game, 300 s, 8 GB limit, all earlier switches on, one run, on the test PC
  (i7-7700K).
- **Desktop**: Ryzen 7 5700X3D, niced, four cores, other work running beside it. Process CPU. Inputs from the recorded Chicago drive.
- *Estimate* marks everything that was not measured. The test PC needs roughly 2-3 times the desktop's CPU time.

## The profile counted waiting as work

The sampling profiler also counts a thread that waits for Python's global lock (GIL: only one thread runs Python at a time). The main
process has many busy threads, so this doubles its share. The kernel's own CPU time per thread gives the real figure:

| Part (test PC, one run) | Sampled | Real CPU-s |
|---|---|---|
| **Main process together** | ~233 | **104-112** |
| Urgent photos under the car | 22 | 12.9 |
| Tree cells made ahead | 20 | 11.5 |
| Snow field, first visit | 13 | 8.3 |
| Photo tiles fetched for the far view (fetch threads) | 10 | 7.9 |
| Map layers unpacked | 19 | 6.7 |
| Sea and lake rasters | 13 | 7.6 |
| Event loop | 9 | 5.6 |
| Far tiles made in the main process | 12.6 | 5.5, about 3 of it unclear |
| Water tile plans | 8.5 | 5.2 |
| Elevation tiles | 17 | 4.5 |
| Place names, street names | 13 | 5.1 |
| Everything else | | ~28 |

The parts are the thread's real time split by its samples, so they are estimates; the total is measured. All other processes together were
counted too high as well, but less: ~800 sampled against ~617 real.

About a third of the urgent photos (4 CPU-s) and part of the tree cells and names were for Phoenix: the replay starts at the level's default
place and only then teleports to Chicago. A player who starts there and teleports pays this too, but it is no driving cost.

## What was built

| Switch | What | Desktop, off -> on | Runs | Drive on the test PC (estimate) |
|---|---|---|---|---|
| `BNGE_PHOTO_FETCH_RAW` | Photo tiles fetched ahead are only stored, not unpacked | 714 far textures: 1,483-1,889 -> 301-322 ms | 3 | 5-6 CPU-s |
| `BNGE_SNOW_GROUND` | Ground heights for the snow map made and stored with less work | 945 cells new: 1,767-1,811 -> 743-753 ms; from disk: 597-608 -> 29 ms | 3 | 3-4 CPU-s, first visit only |
| `BNGE_STREET_BOXES` | Street name: only the streets near the car are measured | 60 places: 5,553-6,685 -> 33-36 ms; with road numbers 6,610-7,377 -> 34-35 ms | 3 | 2 CPU-s |
| `BNGE_SHADE_GRID` | Photo shadows use the grid made a moment before | 3 photos with map data still loading: 3,826-4,150 -> 2,807-2,947 ms | 3 | 1.6 CPU-s |
| `BNGE_VEG_HALVES` | Road widths for tree cells worked out once per map layer | 6 cells, map data in memory: 2,220-2,273 -> 1,937-1,983 ms | 3 | ~1 CPU-s |

What the game waits for: `BNGE_SHADE_GRID` shortens each photo made while the map is still loading by about 0.4 s on the desktop, and the
first full photo after a teleport to a new place is such a photo. `BNGE_STREET_BOXES` removes pauses of about 100 ms (desktop) per question with the GIL held.
The other three only save CPU.

### Photo tiles unpacked for nobody: `BNGE_PHOTO_FETCH_RAW`

The main process fetches photo tiles before the far view needs them. It also unpacked each one, about 4,200 in the drive. But the far
textures are made in the worker processes, which read the files themselves, and under the memory limit the main process keeps only ~33
unpacked tiles. Nearly all were dropped unread.

Now the file is only stored. One exception: a one-colour tile means "no photo here, try the next source", and that needs unpacking. Such
tiles are tiny, so files of up to 4 KB are still unpacked. If a one-colour tile were ever larger, only the head start for its replacement
would be lost, never the picture.

### Snow ground: `BNGE_SNOW_GROUND`

For ~950 map cells around the player the server works out which satellite snow pixel each height sample belongs to. Three changes:

- The map projection is worked out once per row and once per column, not for each of up to 16,600 samples a cell. Same bits. Needs the
  rebuilt kernels (`snowobs_ground_ims_grid`); without them the old kernel runs and the other two changes still count (1,409 ms instead of
  ~750, one run).
- A near cell's heights are read once for both kinds of satellite pixels, not twice.
- Each cell is stored as one plain file with a checksum, not as a zip of nine arrays. Old zip files are still read. A damaged file is made
  again.

### Street name: `BNGE_STREET_BOXES`

The status bar asks for the nearest street. Every road of nine map cells was measured in Python each time. Now each layer keeps a box around
every road and only roads whose box is in reach are measured.

### Shadow grid: `BNGE_SHADE_GRID`

A photo needs six values for every square metre. They are kept for reuse, but only once the land cover is complete. The first photos of a
new place are made before that, so the shadow step worked all six out again, to use two that cannot depend on land cover.

### Road widths for trees: `BNGE_VEG_HALVES`

A tree cell keeps trees off the roads of nine map cells, three times each. The width of every road was put together again each time.

## The questions asked

**Done again elsewhere?**
- Trees, water rasters and map layers made ahead in the main process are written to disk and used by the workers: not waste. What a tree
  cell needs on the way (road specs 2.4, corner areas 1.9 CPU-s) is not passed on, and the road workers make the same.
- Each new elevation tile is written twice, packed for later sessions and plain for the other processes (`BNGE_SHARED_DEM`). Both are used;
  the second costs about 0.5 CPU-s (estimate).

**Done more often than its inputs change?**
- Water tile plans repeat every 15 s while any map cell nearby is missing, and then plan everything again. At most 1-2 CPU-s to gain.
- The first photo of a place is made again when its map data arrives. This is on purpose: the player sees something sooner.

**Done but never used?**
- The unpacked photo tiles (fixed above).
- The snow map reaches 450 km while the view in this run reached 142 km. Most far cells were never drawn. With the switch above that is ~1
  CPU-s on a first visit, so it was left alone; a smaller ring would change what is ready when the player climbs.

**What holds the GIL?** The street search (fixed). The snow, photo and water kernels already release it. The profiled run logged no stall of
the event loop.

## Checked, and not

- Same results with each switch on and off: checksums of every bench above, plus new tests (`test_main_cpu_switches`: random roads, cells at
  the date line, damaged files, blank tiles, a photo asked for while its tile is still being fetched).
- After the merge: 29 test modules with the switches off, those and 5 more (the server tests among them) with the five on, all pass. The 5
  also passed with the switches off, before the merge and before the last fix. The kernel tests for the snow part pass. Not run: all tests
  with *every* switch of the index on together; the benches ran with them on.
- Found on the way: the photo switch first went around the point where test stand-ins supply their own tiles, and asked the real photo
  servers. It now leaves such stand-ins alone.
- **Not checked:** no whole replay, no game, not on the test PC, not on Windows. The drive estimates are the profile's real CPU per part
  times the desktop's ratio.

## Next ideas

None reaches 1 % of a drive (7 CPU-s) alone, so work stopped here.

| Idea | Estimate |
|---|---|
| Road specs and corner areas of a cell shared between the main process and road workers | 2-4 CPU-s |
| Water tile plans: only the part whose map cell arrived | 1-2 CPU-s |
| Snow map only as far as the view reaches | ~1 CPU-s, first visit |
| Replays that start at the destination, so Phoenix is not in the numbers | none; cleaner measurements |
