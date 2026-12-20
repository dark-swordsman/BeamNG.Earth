# 03: Lidar bridge decks off (setting, flight trade-off) (2026-12-19)

## What and why

After 01 and 02, the main process's top cost is still `RoadZ._read.fetch`: about 26 % of its samples, plus its
prefetch loop. That is downloading and decoding USGS 3DEP point clouds (Rust `las_decode`) to measure US bridge decks
along their map lines. Plans also wait on these answers. `BNE_LIDAR_DECKS=off` (an existing switch, `server/roadz.py`)
skips it: bridge and viaduct heights fall back to today's inference from the map's tags and the DEM. For a plane at
100+ m, a deck height error of a metre or two is invisible. For a car on that bridge it is not.

No code change: an existing environment switch, measured on top of 01 and 02.

## Runs

Living room PC, drain mode (90 s cut), fresh `base` copy each, `BNGE_SPECS_KEEP_RULE=1 BNGE_RUNWAY_DTD_MEMO=1` on
both sides.

Chicago (3 runs each):

| | 01 + 02 | + lidar decks off |
|---|---|---|
| server core-s | 604 / 602 / 600 | 404 / 405 / 405 |
| drain after the cut (s) | 112 / 116 / 115 | 51 / 51 / 52 |
| main process / blocks / late pool core-s | ~144 / 173 / ~35 | ~94 / ~87 / ~7 |
| terrain block ready median (s) | 18.5-18.9 | 12.3-13.8 |
| plans waited for | 5-7 (worst ~65 s) | 0 |
| PSS mean / max (MB) | ~7000 / ~11560 | ~6690 / ~10860 |

Phoenix (2 runs each):

| | 01 + 02 | + lidar decks off |
|---|---|---|
| server core-s | 469 / 467 | 376 / 377 |
| road tiles built / median (s) | 8 / 39, 7 / 70 | 18 / 7.9, 18 / 6.0 |
| plans waited for | 4 (worst ~42 s) | 0 |

## Result

**Helped, with a trade-off.**
- Server work: -33 % on Chicago, -19 % on Phoenix.
- Chicago drains in less than half the time.
- No plan waits on either route; Phoenix road tiles arrive ~6x sooner.
- PSS max -6 % on Chicago.

The cost is measured bridge deck heights in the US, which falls back to inference.

Not checked: how the bridges look without it at low altitude (a game run over a lidar bridge with it off).

## For upstream

This one is for flight, not for cars. A flight or high-speed mode could skip lidar decks when the player is above
some height or speed. The decision has to be per session or per cache key, never per tile. `BNE_LIDAR_DECKS` is
a `BNE_*` build switch, so revisit's code key hashes it (`revisit.py`: every `BNE_*` not in `NOT_SWITCHES`) and a
run with it off builds its own items. The project's
CDN answers (`lidarz.py`) may already cover much of this where they exist: worth measuring how often they hit.
