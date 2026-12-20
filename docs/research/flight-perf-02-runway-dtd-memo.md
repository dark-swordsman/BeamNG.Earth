# 02: Runway smoother's D2'D2 made once, not per lambda tried (2026-12-19)

## What and why

With change 01 on, the next profile (`chi-prof-keeprule`, py-spy over a 180 s replay of the Chicago route) showed
`dnp.matmul` as the top self-time function in the far-tile pool (30 %), road tiles (19 %), far buildings (19 %) and
blocks (7.5 %). Every one of those samples came from `runwaygeom._smooth`. That is the Whittaker smoother of an
airport plan: `AirportGrader._plan` -> `plan_group` -> `fit()`.
- `_smooth` builds the dense matrix `D2' D2` (n up to ~300 stations) with the deterministic, non-BLAS `dm_matmul`:
  O(n^3).
- That matrix does not depend on lambda, yet `fit()`'s bisection over `LAMBDAS` calls `_smooth` 7-14 times per
  runway, each building it again.
- O'Hare's plan was made 22 times per run (once per process and runway group; plans are kept per process only).

Change (fork experiment, `BNGE_RUNWAY_DTD_MEMO=1`, `server/runwaygeom.py`): `_dtd(n, ds)` makes the matrix once per
(n, ds) and keeps it read-only, at most 256 entries. The same products in the same order give the same bits: checked
on 65 smoother calls (5 shapes, 13 lambdas each), byte-identical, 1.21 s -> 0.12 s. The runway and airport test
modules pass with it on (6 OK: test_runwaygeom, test_runwaygeom_memory, test_airportgrade, test_airportsmooth,
test_airports, test_runwaymarks).

## Runs

Living room PC, Chicago drain mode (90 s cut), both on top of change 01 (`BNGE_SPECS_KEEP_RULE=1`).

| | 01 only (3 runs) | 01 + 02 (3 runs) |
|---|---|---|
| server core-s | 620 / 604 / 617 | 604 / 602 / 600 |
| far tiles core-s | 186 / 184 / 184 | 172 / 175 / 175 |
| drain after the cut (s) | 115 / 112 / 115 | 112 / 116 / 115 |
| terrain block ready median (s) | 22.3 / 20.6 / 22.7 | 18.9 / 18.7 / 18.5 |
| PSS mean (MB) | 6638 / 6590 / 6598 | 6874 / 7081 / 7065 |

## Result

**Helped (small).**
- Far tiles do 6 % less work and terrain blocks are ready 15 % sooner.
- Total server work -2 %, within noise.
- PSS mean +5 %, probably because more tiles are in flight sooner (the memo itself is a few MB).

The profile overstated the win: py-spy's samples of the far tiles were a smaller share of the run's real CPU than of
its samples. It is airport-dependent: an O'Hare start; a route with no airport gains nothing.

## For upstream

General and exact: hoist `D2' D2` out of `_smooth`, or have the caller pass it in. A bigger step would be a banded
product and a banded solve, O(n), but a banded solve changes the bits (elimination order), so it needs a golden
refresh. Separately, the plans are made in every process: sharing them through the plan cache would remove the 22x.
