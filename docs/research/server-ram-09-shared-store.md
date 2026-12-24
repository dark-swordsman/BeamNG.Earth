# One copy of elevation tiles and road layers for all server processes

2026-12-24. Two switches, both off by default, both built and unit tested. **No server run has been made with them yet.**

- MEASURED: on a Ryzen 7 5700X3D, 4 threads at low priority, on files a normal game session had left in the cache.
- CODE-READ: from the source. ESTIMATED: worked out, not measured.

## In short

- `BNGE_SHARED_DEM=1`: decoded elevation tiles are mapped from one file each, instead of 1 MB private in every process.
- `BNGE_SHARED_LAYERS=1`: finished road layers are mapped from one file per cell. 79 % of a layer becomes shared (MEASURED).
- Mapped pages count nothing in the caches' caps. The system can drop them when memory is short.
- Same output: every tile and layer compared was bit-identical (MEASURED: 300 tiles, 300 real cells).
- The gain is memory. **Little CPU is to be had**: reading back was already cheap.

## Was it worth building? (8 GB limit: main, 2 block, 2 road, 1 far, 1 late)

| | Elevation | Road layers |
|---|---|---|
| Private room the caps give it | 7 x 32 = 224 MB (CODE-READ) | part of 1,426 MB counted for all map layers, ~950 real |
| Can leave private memory | ~200 MB (ESTIMATED) | ~200-350 MB (ESTIMATED: roads 50-60 % of the map layers, 79 % of each, less those a process made itself) |
| Still in RAM once, as file pages | the different tiles in use: 35 % of all at Auto, probably more with small caches | at most the drive's cells, 327 MB raw in the 8 GB run |
| Peak PSS falls by | ~50-150 MB (ESTIMATED) | ~0-250 MB, see "Caps" |
| CPU | 8,271 misses x ~0.8 ms = ~7 core-s of ~980 at most (ESTIMATED) | ~0.4 ms a restore: under 1 core-s here, more on a slower PC |

At Auto elevation held 2,190 MB, 1,435 of it copies (MEASURED earlier, note 01). The best Auto setup caps it at 64 MB a process, so
there is ~700 MB there now.

**Elevation could already be shared.** `BNGE_DEM_MIRROR_ZSTD=0` brings back the older uncompressed mirror, mapped by every
process and outside the caps. It keeps up to 256 or more tiles mapped in each process and writes only the large files. The new
switch keeps the packed mirror, holds as many tiles as the cap says, checks files for damage, and has a smaller bound.

## Elevation: `BNGE_SHARED_DEM=1` (`server/demstore.py`)

- A tile read from the packed mirror, or just made, is written to `dem/decoded/shared/` and mapped back read-only.
- **Name:** the hash of the packed mirror's own path: decoder version, mirror generation, source release, filters, tile.
- **Safe:** written under a temporary name, then linked. A whole file is never replaced. Size, name and crc32 are checked at a
  process's first read. A damaged file is removed and made again.
- **Bounded:** 1,024 MB, least recently read out first. "Clear cache" and the cache's cap cover the folder too.
- **Disk full, or under 2 GB free:** nothing is written for a minute, and tiles are private as before.
- A tile made while a download failed is never shared.

MEASURED, 300 real tiles, a tile. Other tests were running, so go by the CPU column. The files were on a RAM disk: writing to a real
disk was not timed.

| | Wall ms | CPU ms |
|---|---|---|
| Unpack from the packed mirror (today) | 1.8 | 0.84 |
| Write to the store, once per tile | 3.3 | 1.3 |
| Map, a process's first read | 0.35 | 0.21 |
| Map again | 0.015 | 0.015 |

**The price is disk writes:** 1 MB for each different tile, so about 0.75-1.1 GB for a cold drive (ESTIMATED), against
~0.15 MB a tile packed. That is why the uncompressed mirror was given up in November. A warm cache writes nothing.

## Road layers: `BNGE_SHARED_LAYERS=1` (`server/roadlayercache.py`, `mapdata.py`)

The design of note 07, with these points settled:

- `roads.bin` holds the arrays as they are, in place of `roads.zst`. The marker keeps the rest and the crc32.
- **Every array is a view**, also the small ones. With arrays under 64 KB copied, only 48 % of a layer was shared.
- **Still private:** the joined tag columns (Python objects), the layer's state, and the memos. Memos were ~1 GB at Auto.
- A process keeps at most 192 such layers and 256 MB of mappings, least recently used out.
- The pruner counts and removes `roads.bin` with the switch on or off.
- Layers have their own key, so changing the switch on a filled cache makes each road layer once more.

MEASURED, 300 stored cells, read back and held (files on a RAM disk too):

| | Today | Shared |
|---|---|---|
| Private memory | 107 MB | 22 MB |
| Mapped, shared by all | 0 | 84 MB |
| Read back, CPU a layer | 0.9 ms | 0.6 ms |
| On disk | 32 MB | 86 MB |

- The process that makes a layer keeps its private copy until it drops it. Only layers read back are shared.
- Use it with `BNGE_ROADS_SPLIT_KEPT=1`. Without that, split cells are never stored, so never shared.

## Does anything write into a shared array?

- They are read-only: a write raises an error, it can't change data silently.
- A temporary change froze every array of every map layer, then 170 test modules ran. Every write error (43 tests) came from lines
  in the tests that alter their own made-up layers. None came from server code. (Not committed.)
- In that run `test_build_decisions` failed once on a count (28 plans, not 27). It passed on both repeats with the arrays frozen; the
  cause wasn't found.
- `test_shared_layers` runs the road readers on made-up towns with every array mapped: same answers.

## Caps

Shared layers count nearly nothing, so with the caps unchanged the cache fills the room with more layers. That means fewer
reloads at about the same RAM. **To see less RAM, the caps have to come down too** (switches in run D).

## Runs to make

Same 8 GB setup as the best one in note 01, cold cache, plus:

| Run | Added |
|---|---|
| A | nothing |
| B | `BNGE_SHARED_DEM=1` |
| C | `BNGE_SHARED_DEM=1 BNGE_SHARED_LAYERS=1` |
| D | C and `BNGE_MEM_CAP_MB=main.mapdata=96,block.mapdata=192,road.mapdata=144,far.mapdata=96,late.mapdata=96,cip=8,dem=32,plans=32,photo=16,sea=8` |

- D takes the map layers from 1,426 to 960 MB counted, ~310 real (CODE-READ), and stops the other caches taking that room.
- Look at private memory and PSS separately. RSS counts shared pages in every process and will look worse.
- `BNGE_CACHE_LOG_S=30 BNGE_MAP_STATS=1` show the held MB, misses and restored layers.
- Look at disk writes too.

## Next, if C or D helps

1. **Swap the maker's private copy** for the mapped one once it is written, keeping its memos.
2. **Buildings:** 2.4 MB real a cell (17.1 MB for seven, note 07), all fixed arrays. They come from the cell archive, so they need a store of their own,
   keyed by the archive's build, the outline rules and `osmml`'s data. Roughly the work of the road layers.
3. Infrastructure and land use are small once `BNGE_LAZY_TAGS=1` is on: not worth it.
4. **Merged plan sets:** 836 of 1,186 MB were copies at Auto. At 8 GB they are capped at 24-40 MB a process, so little there.

## Not verified

- No server run, no game, no peak or timing from one. Every saving in a run is an estimate.
- **Windows is not tested.** By the code: files are opened so they can be deleted while mapped, a read-only mapping takes no
  commit charge, and a file Windows won't remove stays for a later try.
- A disk read error on a mapped page would end the process on Linux. The map data mirror has had the same risk all along.
- The 300 cells are from one player's cache, not the Chicago drive. Dense cells may share a different part.
- With the switches on, three tests fail that name `roads.zst` or patch the old bound themselves. The other 164 related modules pass.
- `test_plan_neutral` and `test_determinism` fail on this branch's base too, for other code.
