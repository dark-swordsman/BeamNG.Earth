# 06: A new ground photo is rebound once, not once per layer (2026-12-22)

## What and why

When a block's full ground photo arrives (server message `block_base`), `terrain.setBase` gives it to each ground layer
and calls `TerrainBlock:updateMaterial` after each. On the test PC a call takes ~7.5 ms. A city block has 10
layers, so ~77 ms in one frame, and a frame of ~107 ms: the third biggest cause of slow frames warm, the second cold
([car frames](flight-perf-car-frames.md)).

One call rebinds the whole block. So: set the photo on every layer first, then call `updateMaterial` once. If that call fails, the
old way is used. Upstream already removed the per-layer calls from block swaps (`f28432ef7`), but not here.

Switch: **`terrain.ONE_REBIND`** (`terrain.lua`, default `false`). To try it in game:
`require('beamngEarth/terrain').ONE_REBIND = true`. No per-frame work either way.

## Runs

Route, machine and method as in [car frames](flight-perf-car-frames.md). 3 runs each side, off and on alternating.

> Correction (2026-12-24): c1, c3, cr2 and cr3 drove under the terrain from km 2.06
> ([game-smooth-02](game-smooth-02-bridge-and-resends.md)); of the cold columns only c2 against cr1 is a fair pair. Warm is not affected.

| | warm, off (w1-3) | warm, on (wr1-3) | cold, off (c1-3) | cold, on (cr1-3) |
|---|---|---|---|---|
| `setBase` (ms, median) | 76.4 / 77.1 / 78.1 | **7.8 / 7.8 / 7.8** | 78.1 / 76.5 / 77.4 | **7.9 / 8.2 / 8.3** |
| photo spikes a minute | 0.9 (0.8 / 1.1 / 0.9) | **0.2** (0.3 / 0 / 0.1) | 1.6 (1.6 / 1.5 / 1.5) | **0.2** (0.3 / 0.1 / 0.1) |
| lost to photos, ms a minute | 53 | **1** | 86 | **2** |
| all spikes over 50 ms a minute | 13.2 (13.4 / 13.0 / 13.1) | 12.3 (12.7 / 12.4 / 11.8) | 9.4 (10.3 / 8.5 / 9.5) | 8.4 (8.4 / 6.9 / 10.0) |
| over 100 ms a minute | 1.3 (1.2 / 1.4 / 1.2) | **0.3** (0.5 / 0.3 / 0) | 2.2 (2.4 / 2.3 / 2.1) | 1.6 (1.2 / 1.6 / 1.9) |
| all lost ms a minute | 324 (318 / 321 / 332) | **243** (237 / 285 / 208) | 301 (334 / 270 / 299) | 244 (209 / 245 / 277) |
| terrain ready, median (s) | 3.8 / 3.2 / 3.3 | 3.1 / 4.4 / 3.5 | 0.0 / 7.6 / 7.6 | 7.8 / 6.3 / 7.4 |
| road tiles, median (s) | 5.8 / 7.1 / 6.2 | 7.0 / 5.4 / 6.5 | 12.1 / 6.8 / 6.1 | 12.7 / 6.6 / 6.9 |

**The picture is the same.** In game, 10 layers, a different photo put on: one call and ten calls differ in 0.04 % of the
pixels (moving trees and clouds), against ~24-40 % between two different photos. All looked at.

## Result

**Helped.** The photo spike is gone, warm and cold, in all six runs. Warm, lost time falls 25 %, with no overlap between the
runs, and frames over 100 ms mostly go. Cold, the total falls 19 %, but the ranges overlap a little: physics bursts after holds vary a lot. Nothing loads later.

Tests: `test_detail_mode` (one call, every layer set before it, the fallback, off = as before); all 189 mod test modules pass.

Not verified: other game versions than 0.41.0 (whether one call rebinds all layers is the engine's doing), Windows,
and blocks on other levels' materials.

## For upstream

General. In `terrain.setBase`, move `updateMaterial` out of the loop. About five lines. The one risk is the engine's behaviour in other
versions; the check is one look at the ground after a photo refresh.
