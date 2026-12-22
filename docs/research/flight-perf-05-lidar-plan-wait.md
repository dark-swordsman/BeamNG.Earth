# 05: Plans wait for the lidar, the first rough ground doesn't (2026-12-22)

## What and why

Change 4 ([car lidar](flight-perf-car-lidar.md)) removed the ~20 minute stall of a cold downtown Chicago start with
upstream's own switch `BNGE_LIDAR_PREFETCH_WAIT=30`: planning waits for a cell's lidar instead of deciding "take the
rule" for the whole run. Its cost: in Midtown Manhattan, where there is no stall, the first usable terrain came ~27 s
later (44.9 -> 71.7 s). This change keeps the gain and removes the cost.

Switch: **`BNGE_LIDAR_PLAN_WAIT=<seconds>`**, default 0 = off; 30 is what was measured. It sets the same planning wait as
`BNGE_LIDAR_PREFETCH_WAIT` and adds the three parts below.

### What the first rough block waited on

Job traces (`BNGE_JOBTRACE`, single diagnostic runs) of cold starts showed two different waits:

1. **The first rough block after the teleport waited for the lidar itself.** A rough (provisional) block needs no road
   plans, and upstream already made its road paint avoid them (`quick_ground_parts`: the map's own bridge / tunnel tags).
   Two places were missed:
   - `l0roads.corridors` (the roads flattened into the rough ground) used the full `ground_parts`, which asks for the
     lidar: 13.7 s of a 25 s build in Manhattan. Without the wait, that same ask **decided the rule for the run**: the
     block that needs the answer least took the decision for everyone.
   - The quick paint still *placed* roads (`placement_context`: lines shifted by lane tags). A placed road's joint asks
     whether its end is on a deck or in a tunnel, so for the lidar: 4 s, plus waits for other plans, in Chicago.
2. **The next rough blocks waited for no lidar at all: they queued.** `terrain_ready` measures these. On this PC the rough
   blocks have one process, "block-ahead", first come first served, shared with the first block's full ground photo and
   with graded blocks built ahead. Each rough block builds in 2-6 s, but stood behind a photo of 40 s (base) or 54 s
   (with the wait: 21 s of it waiting for lidar), or behind a graded block of up to 77 s, mostly waiting for plans.

### The change

- **A rough block asks no lidar.** Its flattened roads and its paint read the map's own tags and lines
  (`l0roads.corridors`, `surface._placement`). So it neither waits nor decides.
- **After a teleport, the full photo and graded blocks built ahead are handed to that process only once the lidar prefetch
  has read the cells near the block** (`earthd.Server.await_lidar`, `RoadZ.await_prefetch`). The wait is the same, but it
  sits in a thread of the server's own process, so the block process stays free for the rough blocks. It counts only cells
  the prefetch has queued or is reading, not ones whose read failed. It lasts at most the switch's seconds in total per
  teleport, and never applies to a world-frame move while driving.
- **Plans wait as in change 4.**

About 60 lines of glue in `roadz.py`, `earthd.py`, `l0roads.py`, `surface.py`. No pool, watchdog, memory or CPU split code.

### Why it is safe

- **Every process still plans a cell the same way.** The decision is still made in one place (`RoadZ.gap_answers`), once per
  run, by whoever commits the decision file first (`xproc.decide`). Nothing replaces a decision; there are only fewer askers.
- **Nothing provisional is kept.** Rough blocks never go to the block cache and are replaced by the graded block. No plan
  reads anything a rough block made. With the switch on, a rough block doesn't mark the shared layer short either.
- **Cached output is unchanged**, so no format number changes: complete plans don't depend on the switch (byte comparison
  below). The block cache's key takes every `BNGE_*` name it isn't told to ignore, so this one is in it.
- **What a player can see differ**: on the rough ground only, for the seconds it is shown, a bridge that only the lidar or
  the inference finds is flattened like a road, and a road with lane placement tags is painted on its map line.

Considered and not done: **replacing a rule decision once the lidar arrives.** Values made on the rule are kept on layer
objects and in run-wide facts in every process, so each would need invalidating in step: large, and the result would depend
on timing.

### Tests

`server/tests/test_lidar_plan_wait.py` (8 tests): on, a rough block's roads and paint never ask, decide or mark anything,
and off they ask as before; two processes racing on one cell (one reads the lidar in time, one can't) get one answer; a
late cell gives the rule *and* the "short" mark that stops it being kept; the hold waits for near cells only, not failed
ones, once per teleport, never on a world-frame move.

32 server test modules around the change: all pass with the switch off except `test_integration_drive`'s
`MeshDriveTest.test_drive_and_rebase`, which fails with the same assertion on the commit before the change.
`test_env_keys` has 3 failures from this fork's earlier unlisted switches, also there before; the new switch is listed.
With the switch on, `test_latework`'s `test_not_on_disk_the_rule_at_once_and_asked_for` fails by design: it asserts that
planning never waits. In that switch-on pass `test_rule_k2`,
`test_base_photo_snow` and `test_livelate294` also failed, because their stand-in anchors lacked the new field; after a one-line
fix (`cd583be21`, real anchors behave the same) all three pass. `test_integration_drive` fails there as it does without the change.

## Runs

Living room PC (i7-7700K, 4 cores / 8 threads, 31 GB), replays to the server alone, cold (`base` copy), 120 s cut, drained.
Switch runs at `a35ad205f` (3 each, Chicago and Manhattan alternating). Base and wait 30 are the existing runs of change 4
and the car baseline: the code since then differs only by this switch, and off it takes the old path everywhere.
Single values are 3-run means.

**Midtown Manhattan (man17-r1)**

| | base | wait 30 (change 4) | **plan wait 30** (1 / 2 / 3) |
|---|---|---|---|
| first usable terrain, `terrain_ready` median (s) | 44.9 | 71.7 | **6.6** (7.4 / 5.8 / 6.6) |
| slowest `terrain_ready` of the run (s) | 92.0 | 83.9 | **8.1** (9.0 / 8.2 / 7.2) |
| rough blocks, median (s) | 40.5 | 42.3 | **7.0** (7.0 / 7.2 / 6.7) |
| first rough block after the teleport (s) | 16.8 | 12.4 | 15.9 (15.0 / 16.3 / 16.3) |
| graded blocks, `terrain_s` median (s) | 98.0 | 78.8 | 81.6 (77.4 / 84.6 / 83.0) |
| road tiles median (s) | 106.9 | 87.7 | 88.4 (90.8 / 88.5 / 86.0) |
| server core-s | 1,195 | 808 | 865 (868 / 884 / 844) |
| drain after the cut (s) | 208 | 77 | 88 (92 / 93 / 79) |
| server PSS mean / max (MB) | 12,005 / 17,449 | 10,370 / 17,220 | 10,621 / 17,526 |
| cells decided on the rule, start place included | 94 of 110 (run 1) | 0 (run 1) | 0 (all three) |

**Downtown Chicago (car17-r1)**

| | base | wait 30 (change 4) | **plan wait 30** (1 / 2 / 3) |
|---|---|---|---|
| server core-s | 9,482 | 762 | **765** (771 / 761 / 764) |
| drain after the cut (s) | 1,528 | 91 | **72** (70 / 75 / 72) |
| first rough block after the teleport (s) | 15.5 (run 1) | 23.7 (35.8 / 18.2 / 17.0) | **8.7** (8.8 / 8.3 / 9.1) |
| `terrain_ready` median (s) | ~1,199 | 50.0 | 47.9 (47.2 / 48.6 / 48.0) |
| road tiles median (s) | none in 20 min | 82 | 89.2 (90.6 / 89.1 / 88.1) |
| server PSS mean / max (MB) | 13,071 / 17,164 (run 1) | 9,748 / 16,698 | 9,627 / 17,192 |
| cells decided on the rule, start place included | 75 of 90 (run 1) | 0 (run 1) | 0 (all three) |

(`terrain_ready` counts only 2 or 3 blocks a run. Chicago's two are ~25 s and ~70 s, the same with either switch: the 70 s
one stands behind a graded block built ahead that was handed over after the lidar was in, but then waits for road plans
another process is making. Wait 30's Chicago road tile runs were 62.5 / 92.7 / 91.1 s: run 1 is the odd one.)

**Slowed line, Chicago (`BNGE_NET_MBPS=0.25`, one run each)**

| | base | wait 30 | plan wait 30 |
|---|---|---|---|
| first rough block after the teleport (s) | 34.6 | 78.8 | **22.5** |
| cells on the rule | 27 of 35 when stopped | 0 | 0 |
| drain (s) / server core-s | (stopped) | 164 / 490 | 169 / 626 |
| graded blocks / road tiles median (s) | | 120 / 116 | 123 / 130 |

**Plan files** (sha256 of each cell's `.npz`): in all 7 runs every plan is complete (no `.short`), and all cells shared with
the base run's late pool are byte-identical to it (Chicago 14 of 14, Manhattan 12 of 12, slowed line 14 of 14).
Against wait 30: 19 of 19 (Chicago) and 17 of 17 (Manhattan) identical.

**Game run, cold Chicago** (one run each, commit `cd583be21` for the new one; same start and route)

| | base (car17-r1) | wait 30 (car17-pw-r1) | plan wait 30 (car17-plw-r1) |
|---|---|---|---|
| distance driven | 0.51 km in 1,200 s | 2.19 km in 270 s | **6.83 km in 541 s** |
| edge guard holding the car (1 s samples) | 1,164 of 1,200 | 118 of 270 | 132 of 541 |
| `terrain_ready` median / p95 (s) | none after the first blocks | 19.1 / 109 | **7.6 / 41** |
| road tiles delivered, median (s) | none | 33, 17.3 | 122, 10.7 |
| fps after start / frame p99 (ms) | 72.6 / 32.5 | 82.5 / 28.9 | 79.9 / 28.1 |
| frames over 50 / over 100 ms a minute | 5.0 / 0.3 | 13.6 / 5.5 | 10.3 / 1.4 |

- With wait 30 the car was held at 506 m for 1-2 minutes. Here it was held at 888 m for 97 s, then at 1.27 km for 20 s and at
  1.65 km for 15 s, and not once from there to the end (5.2 km).
- **The 97 s hold is what is left of the problem.** The rough block ahead took 117 s. The likely reason is the one seen in the
  traces (not traced in this run): it queued in "block-ahead" behind a graded block waiting for another process's plans.
- The run stopped when the test car's velocity became NaN ("vehicle unstable"), not at a world edge. Cause not looked into.
- The runs differ in length, so whole-run medians favour the longer one. Server PSS max was 17,817 MB (15,738 in the
  shorter wait 30 run).

## Result

**Helped: both gains kept, and the first terrain is far earlier than in base.**

- Manhattan: first usable terrain 44.9 -> **6.6 s** (wait 30: 71.7), with -28 % server core-s against base, graded blocks
  -16 s and road tiles -19 s.
- Chicago: no stall, server work as with wait 30 (765 vs 762 core-s), first rough block 8.7 s (base 15.5, wait 30 23.7).
- Slowed line: no stall, first rough block 22.5 s (base 34.6, wait 30 78.8; one run each).

Costs against wait 30:

- Manhattan +7 % core-s (865 vs 808) and an ~11 s longer drain. Not explained.
- Slowed line: +28 % core-s and road tiles 14 s later (one run each, so it may be noise).
- After a teleport the full ground photo comes up to 30 s later than it could; the stand-in photo shows until then.

Not verified:

- How the rough ground looks with map tags only (no screenshots compared).
- Other PCs. One with a separate photo process, or more than one "block-ahead" process, has less of the queue to win back.
- A blackholed lidar host, and lidar outside the US (same code, other sources).
- Flight starts, warm runs with the switch, and BeamMP.
- Which of the parts gives how much: only the traces show it, one run each. The first version (without the placement fix
  and without holding graded blocks) gave Manhattan's three blocks 9 / 84 / 68 s, so holding the graded blocks is needed.

## For upstream

General, not flight-only. The idea in three steps, each useful alone:

1. **Finish the quick path of the rough block**: `l0roads.corridors` and `placement_context` still ask for the lidar. This is
   worth fixing even with no planning wait: today a rough block decides the rule for the whole run.
2. **Don't let work that waits sit in the process the rough blocks need.** Holding it in the server's process is the small
   fix. The full one is in the pool: let rough blocks overtake photos and graded blocks built ahead, or don't start a graded
   block whose plans another process is still making. That would probably also remove the 97 s hold left in the game run. Not
   tried here, because upstream is rewriting the pool code.
3. With both in place, **a planning wait of 30 s can be the default** without delaying the first ground.

