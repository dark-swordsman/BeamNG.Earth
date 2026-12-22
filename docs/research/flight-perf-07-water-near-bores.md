# 07: Water is checked only against the tunnels near it (2026-12-22)

## What and why

Deep water must not fill a tunnel under it, so the mod cuts rivers and water tiles around each tunnel (`waterguard.lua`). Each time
a road tile with a tunnel comes or goes, and at each `sea` message, it recalculates all of them: every river piece
against every tunnel piece, in one frame. In downtown Chicago that is ~490 river points against up to 578 tunnel pieces: 27-33 ms on average,
up to 65 ms, about 75 times a lap. It was the second biggest cause of slow frames there ([car frames](flight-perf-car-frames.md)).

The change picks, for each river and each water tile, the tunnel pieces whose box comes near it, and tests only those. A piece
left out can't touch the water, so it can't change the result. When a tile is split, its parts start from its shorter list.

Switch: **`waterguard.NEAR_ONLY`** (`waterguard.lua`, default `false`). No per-frame work either way.

## Exact

- Bit-identical output on 60 generated layouts, half of them on whole metres so that boxes nearly touch, some tiles tilted
  (`test_subsea_water`).
- Bit-identical on 6 real inputs saved from the probe lap. Outside the game, on a faster PC: rivers 12.5 -> 1.1 ms, tiles 2.5 -> 0.3 ms.

## Runs

Warm, as in [car frames](flight-perf-car-frames.md), on top of 06. The 06 runs are from ~2 hours earlier; w4, an off run made between these,
matches w1-3.

| | off (w1-4) | 06 (wr1-3) | **06 + 07** (wb1-3) |
|---|---|---|---|
| spikes from `roads_tile`, `roads_drop`, `sea`, a minute | 5.7 | 5.7 | **0 / 0 / 0** |
| all spikes over 50 ms a minute | 13.0 | 12.3 (12.7 / 12.4 / 11.8) | **5.9** (5.6 / 5.8 / 6.1) |
| over 100 ms a minute | 1.2 | 0.3 (0.5 / 0.3 / 0) | 0.1 (0.2 / 0.2 / 0) |
| frames over 33 ms a minute | 28.3 | 27.7 (26.6 / 28.6 / 27.9) | **18.9** (17.5 / 19.2 / 20.0) |
| lost ms a minute | 311 | 243 (237 / 285 / 208) | **145** (147 / 144 / 143) |
| p99 (ms) | 25.6 | 25.7 (25.5 / 26.3 / 25.4) | **23.8** (23.9 / 23.5 / 24.0) |
| worst frame (ms) | 137 | 107 (111 / 112 / 98) | 110 (127 / 109 / 94) |
| slowest `roads_tile` message (ms) | 80 (w4) | 72 (wr1) | 16 / 19 / 19 |
| terrain ready, median (s) | 3.8 / 3.2 / 3.3 / 3.6 | 3.1 / 4.4 / 3.5 | 3.6 / 3.6 / 3.7 |
| road tiles, median (s) | 5.8 / 7.1 / 6.2 / 4.1 | 7.0 / 5.4 / 6.5 | 4.2 / 5.0 / 4.1 |

## Result

**Helped (large) where tunnels are near water.** Those spikes are gone. With 06, a warm drive through downtown Chicago has
under half the slow frames (13.0 -> 5.9 a minute) and loses 54 % less time to them.

- Most of what is left (90 of 145 ms a minute) is the block swap.
- Time lost to road objects also halved (40 -> 19). Not explained: perhaps they shared frames with this work.
- Gains only where there are tunnels and water in the loaded area. Elsewhere the code returns early, as before.

Not verified: cold runs with 07 (its share was ~12 of 301 ms a minute, so little to win), other cities, and the game's own look
(the result is bit-identical, so not compared).

## For upstream

General and exact: no format, protocol or server change, one file.

Four open PRs (1765, 1778, 1779, 1780) carry the same rewrite of `waterguard.lua`, to keep water below bridge decks. It has a grid
for the decks, but on a tunnel change it still tests every river piece against every tunnel piece (`borePieces`, `M.cap`; read
2026-12-22, not run). So the cost would stay, and the same pre-selection fits there; this patch itself would need redoing.
 Rebuilding only the water the changed tunnel touches would
save the rest (~3 ms), but needs care with the block budget, and isn't worth it now.
