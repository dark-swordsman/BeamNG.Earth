# 01: Road specs kept on layers built on the lidar rule (2026-12-19)

## What and why

Road specs (`roads.road_specs`: each map road's width and surface, made by the Rust `RoadRules.road_specs`) are
remembered on the layer object (`feats.__dict__["_road_specs"]`) and, for "clean" layers, in the shared facts.
`_road_specs_kept` counts a making as clean only if the thread saw no download fault **and the layer is not on the
lidar rule** (`_lidar_rule`: the session decided a cell's lidar is missing and builds on a rule instead; nothing built
on it is stored). A making on a ruled layer is therefore not remembered even on its own object, so every caller
makes it again.

Measured with `BNGE_SPECS_LOG=1` (fork: a log line per specs making, with the layer's reason for having no facts cell
and its callers), the Chicago recording's first 90 s then drained (`d-chi-specs2`):

- 15,858 specs makings, 275 s of thread time, against 719 server core-seconds for the whole run.
- 15,454 of them (234 s, 85 %) on lidar-ruled layers; 15,438 of those with no fault at all: the rule was the only
  reason not to keep them.
- The same layer object made up to 1,670 times. Callers: `railways._road_crossings` (8,891 makings, 101 s),
  `railways.road_underpasses` (2,498), vegetation's road masks (~1,000, 49 s), `paintlist.build`, `_bridge_specs`, ...
- Mostly in the terrain-block pool's plan making (plans: road grading, rail crossings).

Change (fork experiment, switch `BNGE_SPECS_KEEP_RULE=1`, `server/roads.py` `_road_specs_kept`): a making with no
fault is kept on its own layer object even when the layer is on the lidar rule. It is still never put in
`_FACTS_MEM` or the shared facts (a ruled layer has no facts cell). Commit on `perf/flight-investigation` after
`834c408bf` (the `BNGE_SPECS_KEEP_RULE` commit).

Why the output should not change: the specs' inputs (`_spec_inputs`, itself kept on the layer; the land cover function
in the key; the regional and marking helpers) are the same for the object's life. A layer's `_lidar_rule` is set once
and never cleared. Upstream already keeps specs made from the same inputs on clean layers, and already keeps a ruled layer's level
ranges for the session (`_cell_ranges`: `keep_session = ... (clean or (rule and reason == "lidar-rule"))`): specs
are the odd one out. The rule's purpose
("nothing built on it is kept") is about storing builds, and builds that read ruled data still fault through their
own paths (`level_ranges`, `_lidar_answers`).

## Runs

Living room PC (i7-7700K 4C/8T, 31 GB), server alone on 4 pinned threads, the chi-low50 recording's first 90 s
replayed then drained to idle (`perfcap.py replay --drain --seconds 90`), fresh `base` copy each.

| | base1 | base2 | base3 | keeprule1 | keeprule2 | keeprule + log |
|---|---|---|---|---|---|---|
| server core-s | 715 | 686 | 726 | 620 | 604 | 617 |
| drain after the cut (s) | 177 | 164 | 173 | 115 | 112 | 115 |
| terrain block ready median (s) | 32.2 | 30.1 | 31.1 | 22.3 | 20.6 | 22.7 |
| road tile median (s) | 87.3 | 91.9 | 86.2 | 62.8 | 61.3 | 62.3 |
| plans waited for (worst s) | 9 (95) | 9 (88) | 9 (91) | 2 (63) | 3 (65) | 3 (64) |
| block pool core-s | 275 | 244 | 276 | 189 | 177 | 188 |
| server PSS mean / max (MB) | 7069 / 10610 | 7021 / 10764 | 7101 / 10924 | 6638 / 11274 | 6590 / 11244 | 6598 / 11234 |
| specs makings | | | | | | 523 (base: 15,858) |

## Result

**Helped.**
- Server work for the same world: -13 % (709 -> 614 core-s mean).
- It finishes 33 % sooner (171 -> 114 s after the cut).
- Terrain blocks ready 29 % sooner, road tiles 29 % sooner, plans waited on 9 -> 3 times.
- The block pool does 30 % less work.

Cost: PSS max +4 % (11.2 vs 10.8 GB; the same work done sooner, and the kept lists), PSS mean -6 %.

Not verified: byte-identical output (the replay's received messages are not saved when it is cut; the argument above
is from the code). One route (Chicago, lidar-covered, where the rule is common); a route without lidar coverage
should see little change.

## For upstream

General, not flight-only: any lidar-covered place on a first visit. In `roads._road_specs_kept`, keep a fault-free
making on the layer object (`memo`) even when `_lidar_rule` is set, and still keep it out of `_FACTS_MEM` and the
shared facts. Worth checking: whether the other `_lidar_rule` exclusions in `roads.py`, for level ranges, rows and
lidar answers, drop per-object memos in the same way. The same log line (`BNGE_SPECS_LOG` in the fork) finds them.
