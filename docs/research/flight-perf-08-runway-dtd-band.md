# 08: Runway smoother's D2'D2 from its five diagonals (2026-12-22)

## What and why

The bound runs ([hotspots](flight-perf-hotspots-farphoto-seadem-airports.md), "Bound runs") showed that airports cost the start at
O'Hare (the usual spawn place) far more than the hotspot study's ~1 %: the first ground block took 18.3 s with airports, 10.6 s without.
O'Hare's four runways are planned 23 times a run, once in each process, and the first block waits for its process's plan.

Change 02 stopped making the smoother's `D2'D2` again for every lambda. The first time for each runway length was still a dense
O(n^3) product (`dnp.matmul`, n up to ~300), of a matrix with five non-zero diagonals. This change writes those five diagonals directly.

Switch: `BNGE_RUNWAY_DTD_BAND=1` (`server/runwaygeom.py`, `_dtd_band`), default off. It works with or without 02; measured on top of it.

## Exact

`dnp.matmul` adds each diagonal element's three products from the top row down, so `(p + q) + p` gives the same bits; the other
diagonals have one or two terms. `tests/test_runway_dtd.py` compares it with the real product at every size from 3 to 139 stations
and every 7th to 420, for three spacings each, and compares the smoother's result byte for byte. The airport tests pass with it on.
No cached output changes, so the switch is in no cache key.

## Runs

Living room PC, `chi-low50-r1` (starts at O'Hare), cold, 90 s cut, drained to idle, 3 runs each, interleaved, commit `04c3e8bc2`.
All with change 01 (`BNGE_SPECS_KEEP_RULE=1`).

| | no runway change | 02 | **02 + 08** | airports off (bound, earlier batch) |
|---|---|---|---|---|
| CPU of all airport plans (s, summed) | 43.7 / 42.0 / 43.5 | 7.5 / 7.8 / 7.7 | **2.0 / 2.0 / 2.0** | 0 |
| one plan's profiles, wall, median (s) | 7.7 / 5.6 / 6.8 | 1.1 / 1.2 / 1.1 | **0.2 / 0.3 / 0.2** | - |
| first ground block (s) | 22.7 / 22.1 / 22.3 | 18.7 / 18.6 / 17.6 | **16.3 / 17.0 / 17.0** | 11.3 / 10.5 / 10.1 |
| server core-s | 567 / 553 / 557 | 544 / 544 / 545 | **539 / 537 / 537** | 508 / 510 / 498 |
| drain after the cut (s) | 106 / 102 / 103 | 105 / 104 / 103 | 104 / 104 / 104 | 92 / 84 / 91 |

"Airports off" also differs in another way: its replay's teleport went through and dropped the old place's work, the others' did
not (see the hotspot write-up). Its first block is before that, so that row compares fairly. Its core-s and drain don't.

## Result

**Helped (small).** The first ground at an airport start comes 1.5 s sooner than with 02, and 5.6 s (25 %) sooner than with neither.
Total server work is 1 % less than with 02, 4 % less than with neither. Nothing changes away from airports.

About 6 s of the airport wait is left. It is not planning any more. On a desktop PC, with a stand-in DEM, applying the airport
ground to a whole block's points takes ~0.5 s, two thirds of it coordinate transforms. The rest is probably reading elevation
for the plan (0.5-2 s wall, almost no CPU) and waiting for a CPU next to the other processes. **That split is not measured.**

Not verified: in game, routes with other airports, Windows.

## For upstream

General and exact, about 15 lines, alone or with 02 (with this one, 02 matters much less). Sharing the plans between processes would now
save little CPU.
