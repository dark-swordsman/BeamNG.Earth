# Server RAM 03: repeated and unneeded work

2026-12-23. How data moves through the server, and where the same work is done more than once. Code reading of this branch, plus logs,
caches, job traces and profiles of earlier runs. No code was changed and no new server run was made.

- **[M]** measured (source given), **[C]** read in the code, **[E]** estimated (arithmetic shown).

## In short

1. **Finished terrain blocks are saved to disk but can never be found again after a server restart.** Two values that are new at every start
   (a process number and a session folder) are part of the lookup key. In ten drives on kept caches, 0 of 166 blocks came back whole [M].
   The fix is two names in one list, and the output stays the same.
2. **The first revisit to a place is nearly a cold build.** The server reads from aerial photos whether roads are paved, and uses the answers
   from the next start on. That changes the keys of everything nearby, though most of the rebuilt results are byte-identical [M]. The warm
   run cost 613 core-s; a run with every built result deleted cost 647 [M].
3. **Each process holds its own copy of the same inputs.** This matters most for peak RAM: elevation tiles (up to 268 MB
   a process [C]), map data (up to 384 MB on the desktop layout [C]) and the airport list (38 MB [M]), in about 12 processes.
4. **The AI traffic road graph is rebuilt from nothing every 400 m** and never saved. One build costs 16-22 core-s in a city [M].
5. Items 1, 2 and 4 save mostly **CPU and waiting time**. Only item 3 lowers the peak directly.

## How the server works

```text
 player position (game, several times a second)
        |
        v
 MAIN PROCESS: decides what is needed, in which order, and sends finished files to the game
        |
        |-- INPUTS, downloaded once, kept on disk; decoded again in every process that reads them
        |     map data (roads, buildings, water, land use)   elevation   lidar at bridges   photos   airports
        |
        |-- ROAD FACTS   per map cell (~1.8 km here): width, lanes, bridge or tunnel, level
        |        |
        |        v
        |-- ROAD PLANS   per map cell: the height of every road, rail, bridge and tunnel
        |        |
        |        +--------------------+---------------------+--------------------+
        |        v                    v                     v                    v
        |   TERRAIN BLOCK        ROAD TILES 256 m      FAR TILES            AI ROAD GRAPH
        |   1 km, 1 m grid       roads, signs,         ground out to        2.2 km square
        |   follows the car      buildings, trees      the horizon          traffic only
        |   [block pool, 2]      [road pool, 3]        [far pool, 3-4]      [road pool]
        |        |                    |                     |                    |
        +--------+--------------------+---------------------+--------------------+--> files + message to the game
```

Plans are the shared base: blocks, road tiles and near far tiles all wait for the plans of the cells they touch.

### Each stage

"Revisit" is the shared disk store of finished items (`revisit.py`). "Code" in a key is a hash of nearly all server source files.

| Stage | In -> out | Size and type | Made by, how often | Kept in memory | Kept on disk, key | Lost when |
|---|---|---|---|---|---|---|
| Map data (`mapdata.py`) | downloads -> decoded layers per cell | arrays with text columns | any process, on first read | each process, LRU, 256 MB default, at least 384 on the desktop layout | raw layers; the decoded **roads** layer only (`roadlayercache.py`), keyed by code, file stamp and tag versions | code change, weekly data |
| Elevation (`dem.py`) | WebP -> heights | 512 x 512 float32, 1 MiB | any process | each process, up to 256 tiles | packed copy, 115-175 KB, by release and decoder version | new release, age |
| Lidar (`roadz.py`) | point clouds -> deck heights | small arrays per cell | mostly main | per process | `roadz/`, per cell | format or map change |
| Photos (`imagery.py`) | 256 px tiles -> corrected tiles | 8-bit RGB | main, far pool | main 512 decoded tiles, workers 96 | raw, and corrected as JPEG | settings |
| Road facts (`roads.py`) | roads -> specs | Python objects | any process | per process | revisit, by format number (some with land cover in them: never) | format, data |
| Road plans (`grading.py`, `plancache.py`) | facts, elevation, lidar -> profiles | arrays per cell | first process to ask; others wait on a lock | per process | revisit and a folder per run, by format number, **surface verdicts**, data versions | format, data, verdicts |
| Terrain block (`blockworker.py`, `heightmap.py`) | elevation + plans -> ground | computed as float64 128 m chunks, sent as 16-bit 1024² | block pool; new block about each 128-384 m, usually rough first, then graded | 512 chunks a frame, 64 MB | `blocks/`: code **+ all of earthd.py + every BNGE_ setting not on an ignore list** | **every server start** |
| Block photo (`genground.py`) | photo + land cover -> texture | DXT1 | block pool or main | little | revisit, code, exact anchor position | code, data |
| Road tile content (`_geo_content`) | roads + plans -> meshes | float arrays | road pool, per tile in range | some | revisit `roadsg`, geographic key | code, data, verdicts |
| Road tile skin (`_skin_key`) | content -> game file | file | road pool, each send | no | revisit `rskin`: content + exact anchor + zoom + wear | a new anchor or any content miss |
| Buildings, trees, signs | map data, canopy -> instances | meshes, lists | road pool, far building process | some | revisit; trees per cell | code, data, verdicts (trees) |
| Far tiles (`farfield.py`) | elevation + plans + photo -> mesh, texture | 32² or 64² grid | far pool; each level built from elevation, not from the finer level | main keeps the list | revisit, exact anchor or global tile | code, data, verdicts |
| Water (`seacarve.py`) | water polygons -> depth raster | ~1088² per cell | any process, on first read | per process | per cell, by version | version, data |
| AI road graph (`navgraph.py`) | roads, bridges, tunnels -> nodes | JSON, 2.2 km square | road pool, every 400 m | no | **nothing** | always |

Only complete results are kept. If any input was missing (a failed download, lidar not there yet), the item is sent but not saved [C].

## What is recomputed, and when

| Event | What misses |
|---|---|
| Restart, same version | **All terrain blocks** (finding 1). After the first visit also everything near a road with a new surface verdict (finding 2) |
| Small server update | Everything except plans and road facts: the key hashes nearly all server files. Blocks go on any edit to `earthd.py` too |
| Weekly data build | Everything, plans too: the data versions are in every key (`mapdata.versions`, mapdata.py:1073) |
| Drive back over the same road, same run | AI road graph rebuilt. Road tile files made again if the anchor or details differ: one tile was sent 2-4 times a drive |

### Why a warm start costs 613 core-s

Warm Chicago drain, run `w-car-base1` [M]: blocks 253 core-s, far tiles 158, road tiles 97, main 70, far buildings 13, late 12.

- Blocks: all built again (finding 1).
- Plans: 14 of 15 Chicago cells made again under a new key (finding 2). First graded block 102 s after it was asked for.
- Far tiles: 4 of 155 restored. The cold run had saved only 16 Chicago far tiles and no road content, because lidar was still missing when
  they were built.
- 107 far photo renders and 8 block photo renders.
- Same drive with all built outputs deleted and lidar kept (`bcl-car1`): 647 core-s. **The saved results were worth about 5 %.**

A warm cache works better later. On about the fifth visit (`g-w4`) road content hit 126 of 132, yet blocks hit 0 of 26.

## Findings, ranked by saving at the peak

### 1. One shared copy of the elevation tiles

- **Waste:** the packed disk copy (default since 2026-11-13) means each process unpacks its own 1 MiB tiles, up to 256 (dem.py:106). A comment in
  the code says road, block, late and far-tile processes all fill that. Before, tiles were plain files mapped into memory and shared.
- **Change:** `BNGE_DEM_MIRROR_ZSTD=0` brings the shared files back; it needs no code. A later version could use one shared memory area.
- **Saving at the peak [E]:** 12 processes x 268 MB = 3.2 GB ceiling, less one shared set (~1.1 GB for a 30 km drive, per dem.py) = **up to
  ~2.1 GB on Auto**. On the 6 GB layout, 6 processes x 192 tiles = 1.2 GB, so perhaps 0.3-0.7 GB. Mapped pages can also be dropped by the system.
- **Effort** none to small. **Risk:** 1.1-3.1 GB more disk writes on a cold visit (code comment). **Output** exact.
- **Experiment:** same cold drive with 0 and 1; compare peak PSS and disk writes. Compare with `BNGE_DEM_MEM_TILES=64` (report 04), which is simpler.

### 2. One shared, decoded copy of the map data

- **Waste [M, job trace `t-car-plw2`, 2 minutes and drain]:** 1,627 road-layer decodes in 12 processes; main alone 501. Also land cover 754, water 490,
  buildings 379. Even the saved decoded roads layer is unpacked and copied: ~972 reads, 1.94 GB of arrays.
- **Change:** store decoded layers as plain arrays that every process maps read-only. Text columns as codes (report 04 found ~95 % padding).
- **Saving at the peak [E]:** the ceiling is 12 x 384 MB = 4.6 GB on Auto. How full the caches are was not measured, so take **1-3 GB as a guess**.
  CPU: not separable; decode times in the trace include waiting.
- **Effort** large: code writes into some layers today. **Risk** medium. **Output** exact if the arrays are equal.
- **Experiment:** first log each process's map cache size at the peak. If the sum is under 1 GB, drop the idea.

### 3. Airport list as shared arrays

- **Waste [M, one worker load on the test PC]:** each worker loads 19,635 runways worldwide as Python objects: **37.7 MB and 0.26 core-s**.
- **Change:** one mapped array file; make objects only for runways near the player.
- **Saving at the peak [E]:** 11 workers x 37.7 = **~415 MB on Auto**, 5 workers = ~190 MB on the 6 GB layout.
- **Effort** small to medium. **Risk** low. **Output** exact if order is kept.
- **Experiment:** start idle workers with airports on and off; compare PSS.

### 4. Terrain blocks lost at every restart (bug)

- **Waste:** `BNGE_GPU_OWNER` (process number, fast.py:245) and `BNGE_PAGES_SESSION` (process number and time, pagesdata.py:197) are set at each
  start and are not in `_ENV_IGNORED` (blockcache.py:134). They are also in the note that finds a place's last version, so "show the old block while
  rebuilding" can't work either. `test_env_keys.py` lists both as known per-run values.
- **Evidence [M]:** 0 of 166 blocks restored whole over ten drives. The earliest of them may have been first visits, but `g-w4` was about the fifth and
  still got 0 of 26. On one kept cache 1,454 height chunks held only 583 different contents: 67 of 111 MB were copies.
- **Change:** add both names to the ignore list. Check first that the session's data versions are in the key already
  (`mapdata.versions` covers the ones read here).
- **Saving:** in `g-w4` the block pool used 211 of 1,010 core-s, and the first graded block came after 38 s. **Up to ~200 core-s [E]**, and the first
  ground much sooner. **Peak RAM: unknown**; block processes would load less, but still start.
- **Effort** tiny. **Risk** low. **Output** exact.
- **Experiment:** two warm drains on the same cache, with the change. Count blocks without build stages.

### 5. Surface verdicts that re-key a whole area

- **Waste [M]:** 14-15 of 15 plans made twice. Of the pairs, 10 of 14 and 11 of 15 are byte-identical. On a longer-used cache 819 of 989 far
  tiles and 87 of 117 road contents are too. The rest differ for real (one plan by up to 0.63 m), so the verdicts can't just be ignored.
- **Change:** put in the key only the verdicts of roads the item read, and only where they change the road's surface from the regional default.
- **Saving:** most of the first revisit's plan and far work: plans alone ~20 core-s a cell [M] x 10 = **~200 core-s [E]**. Peak: small.
- **Effort** medium. **Risk** medium: a missed input would serve stale roads. **Output** exact if the key is complete.
- **Experiment:** cold run, then two warm runs. If the second warm run is much cheaper than the first, this is the cause. Or drain with verdicts fixed.

### 6. AI road graph rebuilt every 400 m

- **Waste:** 22.1 core-s a build in Chicago, 16.0 in Manhattan [M]. Neighbouring windows share about 80 % of their area: (2,200 - 400) / 2,200.
- **Size [E]:** 6,480 m / 400 m = 16 builds x 22 = up to ~350 of `g-w4`'s 1,010 core-s. **Not confirmed:** 22 was a first, cold build, and later ones may
  be cheaper. Road tiles explain only ~121 of that pool's 591 core-s [M], so something large is there.
- **Change:** keep the heights and pieces per map cell and join them; skip it when traffic is off.
- **Saving:** CPU, and one road process less busy. That may allow **one road process instead of three, which saved 3.2 GB at the peak** in an
  earlier test but delayed trees by minutes.
- **Effort** medium. **Risk** medium at the joins. **Output** exact only if the join is; otherwise traffic paths shift slightly.
- **Experiment:** the same drive with traffic off. If the road pool stays near 590 core-s, this idea is wrong.

### 7. Smaller items

| What | Evidence | Change |
|---|---|---|
| Work for the last place, before a teleport | ~55 coarse tiles, a block, two photos, four plans near the old spot [M] | Wait briefly for the first position. Partly an effect of our recordings |
| Rough block finished after the graded one, or just before it | Seen in `g-w4` and `w-car` logs [M] | Cancel the rough one when the graded one is close |
| Four plans made at once by threads in one process | ~100 s each for 17-26 core-s of work [M]; 34 waits on plan locks, 794 s in total | Spread plans over processes, or fewer at a time. Order only: exact |
| Far tiles saved only when lidar was there | 16 kept of a whole cold run [M] | Save tiles whose own area reads no lidar. The kept-specs change does this for road facts |
| Road tile files keyed by exact anchor | 24 of ~70 hits [M] | Store in tile-local coordinates. Rounding may change by a height step: not exact |
| Source files hashed in each process | 0.36 core-s each [M], source installs only | Hand the hash down from main |

## Suggested order

1. Finding 4: tiny, exact, and it makes every later warm measurement honest.
2. The two no-code memory runs: `BNGE_DEM_MIRROR_ZSTD=0` and `BNGE_DEM_MEM_TILES=64`.
3. The traffic-off drive, to prove or kill finding 6.
4. Finding 3, then log map cache sizes to decide on finding 2.

**None of this alone reaches 8 GB from ~18 GB.** Findings 1-3 add up to roughly 3.5-5.5 GB on Auto [E], and part of that rests on a guess. The process count
still has to come down.

## Not verified

- No fix was tried. Savings marked [E] are arithmetic, not results.
- The kept caches had been copied between folders in some runs. That changes the session path too, but the process number and time alone
  change the key at every start.
- What fills the rest of the road pool in `g-w4`. The profiles available cover a start, not a drive; the graph was ~8 % of the road pool there.
- The py-spy profiles overstate some work: they put ~37 s on source hashing where a direct run gives ~4 core-s for 11 processes. No size here
  rests on them.
- Water, lidar and building stages were read less closely than blocks, plans and road tiles.
- Only US city routes were looked at.
