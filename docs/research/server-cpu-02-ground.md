# Server CPU 02: terrain, photos, far tiles, trees, railways

What the server's workers compute for the ground, and what was made cheaper. Every change is **off by default** with its own switch, and
the old code is still there. Downtown Chicago throughout.

## In short

- **Block photos cost about a third less CPU** and **far tiles 8-14 % less inside one worker**, with identical results in every recorded job.
- **On top of that, the far workers no longer repeat each other's ground squares**: 41 squares were rendered 122 times in one drive, about
  58 of 88 CPU-s for nothing (estimated from the counts; the recorded jobs are one worker, so their numbers do not show it).
- Block builds, road plans and road tiles gain nothing measurable here; the big gain in block builds is `BNGE_COVER_BOXES`
  ([cpu-03](server-cpu-03-shared-work.md)).

- The biggest finds were repeated work, not slow maths: the far workers each rendered nearly every ground square for themselves, a steel
  bridge's height was solved again for each window of track, and tunnel masks were worked out for tunnels nowhere near.
- No whole drive has been run with these switches on yet.

## How it was measured

- **Recorded jobs** (`tools/jobbench.py`): the real worker jobs of a cold Chicago drive, run again alone, in order, offline, on the desktop
  (Ryzen 7 5700X3D, cores 4-7), old and new, two pairs. CPU time of the process. The bench compares a digest of each result and file.
- **Profile**: one cold drive on the test PC (i7-7700K, a 4-core from 2017) with BNGE_SAMPLE=cpu, without these switches.
- **Isolated**: one function on real or made-up input, old and new.
- Kernels were built with the release profile for the recorded jobs, a quicker development profile for the isolated numbers. The local build
  lacks the assembler that the JPEG code uses, so the isolated photo numbers hold ~55 ms of JPEG time on both sides that players do not have.

### The recorded jobs, old -> new (CPU-s)

"Merged" is the old code with only `BNGE_COVER_BOXES` and `BNGE_RAIL_LIMIT_VEC` (not from this work). "All" adds every switch below but the photo
service one. "All" was run twice; the second run shared the PC with another load.

| Jobs | Original (2 runs) | Merged (1 run) | All (2 runs) | From this work |
|---|---|---|---|---|
| base_photo, 8 | 21.5, 22.4 | 21.1 | 14.1, 17.0 | -20 to -33 % |
| far_tile, 397 | 114.0, 118.4 | 97.6 | 89.4, 83.8 | -8 to -14 % |
| build, 13 | 39.2, 39.2 | 25.5 | 25.2, 29.1 | none shown |
| plan_cell, 8 | 35.9, 34.6 | 30.6 | 31.6, 31.2 | none |
| far_global_tile, 317 | 20.5, 20.4 | 19.5 | 20.4, 19.0 | none |
| roads_geo, 98 | not run | 163.4 | 167.5 (1 run) | none |

- **Same results:** block worker (29 jobs, with `BNGE_FAST_PNG` off) and far worker (773 jobs): every record and file identical. Road
  worker: every file identical. Its records
  differ, but so do those of two unchanged runs, so they prove nothing either way.
- Peak memory of the worker processes hardly moves (block 1,479 -> 1,450 MB). In four processes sharing squares, each held 28-87 MB less
  private memory (12 squares).

## Every change

"Same bytes": the result is identical with the switch on and off, shown by the named test. All tests are in
`server/tests/test_ground_cpu.py` unless another is named.

| Change | Switch | Isolated test (inputs) | Same bytes? | Alone, old -> new | Not covered |
|---|---|---|---|---|---|
| Far ground squares: one far worker renders a square, the others map its file | `BNGE_FAR_SQ_ONCE` | FarSquaresSharedTest (tile cut from own / shared squares, short squares, other inputs, damaged files, 4 asking at once) | yes; 12 real squares and 14 real tiles too | 4 workers, 12 squares: 1.91 -> 0.62 CPU-s a square. Drive: 41 squares were rendered 122 times (88 CPU-s) | Windows (a mapped file cannot be removed: left for the next writer); a full drive |
| Kernels in quicker forms: generated ground, road corridors, disc maxima, tone paint, enlarging, rock, roof fill, regions, grid, noise, canopy, road ghosts | `BNGE_FAST_KERNELS` (1 = all, or bits: ground 1, trees 2, photo 4) | FastKernelTest (random and edge inputs per kernel), FadedTextureTest | yes; 8 real photos, 14 far tiles too | photo 1.97 -> 1.38 CPU-s; far tile with squares ready 1.01 -> 0.49 (14 tiles) | other CPUs than x86-64 |
| A block's height map and masks through a quicker PNG encoder | `BNGE_FAST_PNG` | FastPngTest (decoded pixels) | same pixels, **other file bytes** | height map 21.9 -> 4.7 ms, 531 -> 344 KB | the game reading these PNGs |
| Bridge deck heights that rails ask for kept | `BNGE_RAIL_BRIDGE_MEMO` | BridgeMemoTest | yes; 205 real windows | 5.2 -> 3.56 CPU-s; with the older `BNGE_RAIL_LIMIT_VEC` 1.55 | |
| A track window read short made once per build | `BNGE_RAIL_SHORT_JOB` | ShortWindowTest | the build stays marked short, as before | see Railways | gain in a drive (upper bound only) |
| Lots and building rings of a map layer worked out once | `BNGE_LOTS_AT_ONCE` | LotsAtOnceTest | yes | part of the photo number | |
| What a map layer draws in the generated ground kept on the layer | `BNGE_GROUND_LAYER_MEMO` | LayerMemoTest | yes | part of the photo number | |
| Ramp gores: only the carriageways near a ramp's end | `BNGE_GORES_NEAR` | GoresNearTest (random roads, ties, broken lines, ends at the very reach) | yes; 4 real squares | 0.85 -> 0.11 CPU-s (4 squares). Drive: ~17 CPU-s spent here | |
| A tree cell built by one process, the others wait | `BNGE_VEG_ONCE` | in test_vegetation | yes | small | gain in a drive |
| A country's photo service not asked far inside another country | `BNGE_PHOTO_ABROAD_SKIP` (in the cache keys) | PhotoAbroadTest; the real borders at ten cities by hand | not promised: photos of a service > ~20 km outside its country are no longer used | 120 s of waiting in the recorded drive | gain in a drive; islets near another country's coast |

`BNGE_ZONES_NEAR` (this branch) and `BNGE_COVER_BOXES` ([cpu-03](server-cpu-03-shared-work.md)) were the same idea. On 65 recorded calls:
old 13.8 CPU-s, ZONES_NEAR 0.073, COVER_BOXES 0.043, same masks. COVER_BOXES also remembers each tunnel's box, so ZONES_NEAR is gone.

## Railways: short and complete windows

A track window is *short* when some elevation or map data was not there yet. Short windows are not kept, so they are made again.

- **Normal cold drive** (log of one, test PC): 5,000 of 5,575 windows made came out short; **3** were complete. They took 928 of 972 s of
  wall time.
- **Data all on disk** (desktop): 206 windows, all complete, 10.5 s of wall time.
- So keeping complete windows does almost nothing in a cold drive. What helps there is making each one cheaper (`BNGE_RAIL_LIMIT_VEC` +
  `BNGE_RAIL_BRIDGE_MEMO`: 5.2 -> 1.55 CPU-s for 205 windows, 3 runs, same digest) and not repeating a short one inside one build
  (`BNGE_RAIL_SHORT_JOB`).
- How much time-limited reuse could save at most, from the same log (972 s of making windows): kept 1 s -> 748 s left, 5 s -> 377,
  10 s -> 266, 30 s -> 161. A short window is never served past its build and never written to disk as complete.

## The Ontario photo service

Each regional photo service has a rectangle where it is asked. Ontario's is 41.7-56.9 N, 95.2-74.3 W, which holds Chicago and
Minneapolis. In the recorded drive it was asked 5 times, 4 of them timed out at 30 s. `BNGE_PHOTO_ABROAD_SKIP=1` also looks at the bundled
country borders: a service is skipped when nothing within ~20 km of the tile is in its country and another country is. Chicago and
Minneapolis skip Ontario; Detroit, Windsor and Buffalo still ask. Milan no longer asks France, Munich no longer Austria.

## New kernel exports

The switches with kernels need a rebuilt module (`server/earthfast.*`, not in this branch; without it they run the old way). No existing
signature changed; the version number is left to the maintainer.

- `set_fast_kernels(bits: u32) -> u32`
- `png_grey16(a: u16 (h, w)) -> bytes`, `png_mask(idx: u8 (h, w), value: u8) -> bytes`
- `gg_canopy(mx, my: f64 (h, w), rasters: [(u8 (r, c), x0, y0, dx, dy, nodata)], empty: u8) -> u8 (h, w)`
- `gg_cells(mx, my: f64 (h, w), half, span: f64, nz: i64) -> ([i64], u8 (h, w)) | None`

## Tried and dropped

- JPEG through Pillow: only faster than this desktop's own build, not than the shipped module.
- Station item centres in Rust: no gain on 44 real stations (1.18 -> 1.12 CPU-s cold, 0.49 -> 0.51 warm).
- Another elevation decoder: 3.2 ms a tile now, the image library 2.7. Not worth it; sharing decoded tiles (`BNGE_SHARED_DEM`) removes repeats.

## Next, by expected gain

1. One cold drive with everything on: nothing here has been through a whole run. Expected from the parts (estimate): far squares ~58 CPU-s,
   photos ~20-30, gores ~14, on a drive of ~1,200.
2. Photos and far tiles share no work: a block's photo makes its ground again at a finer texel. Not studied.
3. Road specs and corner pads for tree cells: ~10 CPU-s in the main process.
4. The rest of the far worker is flat: no single function over 6 of ~110 CPU-s in the recorded jobs with all switches on.
