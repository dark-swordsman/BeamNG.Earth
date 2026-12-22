# Car-speed baseline: dense Chicago at ground level (2026-12-21)

A baseline at car speed beside the Chicago flight baseline (chi-low50), and changes 01 and 02 measured on it.
Background and method: [flight-perf-2026-12-19.md](flight-perf-2026-12-19.md); the list of changes:
[flight-perf-changes.md](flight-perf-changes.md).

## Route and method

- **Profile** `tools/perfcap/profiles/chicago_car17.json`: a loop of downtown streets from State & Roosevelt (41.8675,
  -87.6278). North on State across the river to Chicago Ave, then south on Clark through the Loop, west on Roosevelt,
  north on Halsted, east on Grand, and south on Michigan. 17 m/s (38 mph) at ground level along a fixed path
  (`drive.py` per-frame driver, test car, no traffic), 15 km.
- **Recording** `car17-r1`: one cold game drive (fresh copy of the `base` cache, which holds only the global downloads
  made at the spawn place, so Chicago is a first visit), with the game's messages recorded (`BNGE_HOST_RECORD`).
  `record_run.sh car17-r1 chicago_car17.json 41.8675,-87.6278`, 1200 s limit.
- **Replays**: that recording played to the server alone in drain mode: `perfcap.py replay --drain --seconds 120
  --drain-max 2400` (the first 120 s of frames, then the connection kept until the server is idle, so the same work
  each run). Cold = fresh `base` copy. Warm = the same cache again right after its cold run. Base and 01+02 runs were
  interleaved (`batch-car.sh`), 3 runs each, cold and warm.
- **Machine**: the living room test PC (i7-7700K 4C/8T, 31 GB, RTX 2080 Super at 130 W, CachyOS, BeamNG.drive 0.41.0),
  dev from source at `35cd5b850` (this branch, with the fork's switches; the replays need no game). Another service's LLM on that PC (about 18.6 GB RAM, most of the game GPU's VRAM, some CPU) was stopped for
  the whole session (15:15-18:53) and restarted afterwards.
- **Why the cut is 120 s, not 90 s like the flight**: the car covers only about 500 m before it is held (below), so
  later frames add no new world. A cold drain takes about 25 min. I kept the full drain rather than a cap, because a
  capped run is a fixed-length run on a saturated server, where savings don't show (the q-chi sweep).

## What the game run showed: the car is held for 20 minutes

In the recorded drive the car covered 506 m in its first 36 s, then **the mod's edge guard held it for the remaining
~19 minutes** (`guard: hold`, game paused). The next terrain block (asked for at ~40 s, re-sent at 220 s: "terrain
request unanswered for 120 s") never arrived before the 1200 s limit. No road tile was delivered either: the 4
downtown road geotiles each ran for 400-800 s of CPU. One went idle and was restarted at 827 s, then built again
(3 worker restarts in the run). Stack dumps show road tiles waiting on cell plans (`plancache.claim` in
`grading._plan_cell`) being made by other processes. Lidar downloads were slow too: 55 cells, 278 MB, 8 failed in 500 s.

Game side over the run: 72.6 fps, frame p99 32.5 ms, 5 frames over 50 ms a minute, engine CPU 14.2 ms mean, GPU
wait 1.3 ms. Mod parts: roads 1.01 ms a frame (max 29.6), sea+trees 0.62 (max 57.9), net 0.2 (max 101.5). Most of
the run is a paused game, so these frame numbers describe waiting, not driving.

While the car is held, the server takes **every core**, by design: "edge hold: every core (759 server threads on
CPUs 0-7)". The flight runs stayed on their 4 pinned threads (p95 405 %). The car drains run at 550-600 % mean (p95
800 %), so their drain times are not comparable with the flight's on CPU count. Their core-seconds are.

Server over the recorded run: PSS 12.8 GB mean / 14.4 GB max, 568 % CPU mean, 6,854 core-s, 40 plan waits (worst
240 s).

## Baseline numbers

Cold (120 s of the recording, then drained):

| | c-car-base1 | c-car-base2 | c-car-base3 | mean | spread |
|---|---|---|---|---|---|
| server core-s | 9789 | 9368 | 9290 | 9482 | -2 / +3 % |
| drain after the cut (s) | 1509 | 1536 | 1540 | 1528 | ±1 % |
| server PSS mean / max (MB) | 13071 / 17164 | 12964 / 15351 | 13169 / 15580 | 13068 / 16032 | ±1 % / ±7 % |
| terrain ready median (s) | 1149 | 1231 | 1217 | 1199 | ±4 % |
| provisional block median (s) | 579 | 619 | 612 | 603 | |
| plans waited (worst s) | 50 (240) | 42 (240) | 43 (240) | | |
| workers restarted | 4 | 6 | 6 | | |

Warm (the same cache right after):

| | w-car-base1 | w-car-base2 | w-car-base3 | mean | spread |
|---|---|---|---|---|---|
| server core-s | 609 | 616 | 615 | 613 | ±1 % |
| drain after the cut (s) | 46 | 47 | 46 | 46 | ±1 s |
| server PSS mean / max (MB) | 8002 / 14799 | 7997 / 14951 | 7975 / 14762 | 7991 / 14837 | <1 % |
| terrain ready median (s) | 55.6 | 56.6 | 57.6 | 56.6 | |
| road tile median (s) | 65.6 | 66.1 | 64.9 | 65.5 | |
| plans waited (worst s) | 12 (54) | 12 (54) | 11 (53) | | |

Run-to-run spread is small: cold core-s within -2 / +3 %, warm within 1 %. Drain mode resolves a change of about
5 % cold, 2-3 % warm.

## Where the server's time goes at car speed (vs the flight profile)

Core-seconds per pool, cold drain means (car: 120 s cut, c-car-base1..3; flight: chi-low50 90 s cut, d-chi-base1..3):

| Pool | Car, core-s (share) | Flight, core-s (share) |
|---|---|---|
| terrain blocks | 3205 (34 %) | ~265 (37 %) |
| far tiles | 2939 (31 %) | ~186 (26 %) |
| road tiles | 1968 (21 %) | ~67 (9 %) |
| main process | 1253 (13 %) | ~142 (20 %) |
| late / far buildings | 91 / 17 | ~36 / ~6 |
| **total** | **9482** | **709** |

- **A cold downtown start costs about 13 times the server work of the flight's 90 s** (9,482 vs 709 core-s), for a
  smaller piece of world: 3 terrain blocks vs 6. Dense downtown at ground level is far heavier per block than the
  suburbs the flight crosses at 150 m.
- **Road tiles have more than twice the flight's share** (21 % vs 9 %) and are the slowest single item: no road tile
  arrives within the first 20 minutes cold. They wait on cell plans (road grading) from the block pool: 42-50 plan
  waits, worst 240 s (the flight run: 9, worst 95 s).
- Terrain blocks (cell plans, road grading) and far tiles stay the two biggest pools, as in flight.
- **Road-spec making is still large here** (`BNGE_SPECS_LOG=1`, a 300 s replay without drain, `s-car-specs`, not a
  timing run): 8,197 makings, 321 s of thread time, against 880 server core-s over those 300 s. 4,115 of them are on
  lidar-ruled layers with no fault (what 01 keeps). **3,325 are on layers marked faulty** (`why=marked`, a download
  fault in the making), which nothing keeps. One layer object was made 3,380 times. Callers: rail crossings
  (`railways._road_crossings`, 2,364), bridge specs (1,299), road joints (1,256), vegetation road masks (664). In the
  flight run almost all makings were the lidar-ruled kind (15,454 of 15,858) and only 223 were marked.
- **Warm is not free either**: 613 core-s and 46 s to drain for world already built. Terrain is ready after 57 s and
  road tiles after 66 s, with 11-12 plan waits. Block pool 254, far tiles 162, road tiles 96 core-s. What a warm
  cache still recomputes is a lead for normal car use.

## 01 + 02 on the car route

`BNGE_SPECS_KEEP_RULE=1 BNGE_RUNWAY_DTD_MEMO=1` (03 not used; parked). Same runs, interleaved.

| Cold | base mean (3) | 01+02 runs | 01+02 mean | change |
|---|---|---|---|---|
| server core-s | 9482 | 9740 / 10295 / 9561 | 9865 | +4 % (kd2 is high; within ~2x the spread) |
| drain after the cut (s) | 1528 | 1558 / 1661 / 1541 | 1587 | +4 % |
| terrain ready median (s) | 1199 | 1153 / 1194 / 1138 | 1162 | -3 % (inside the base spread) |
| main process core-s | 1253 | 1072 / 1065 / 1048 | 1062 | **-15 %** |
| terrain block pool core-s | 3205 | 3096 / 3195 / 3063 | 3118 | -3 % |
| far tile pool core-s | 2939 | 3757 / 3430 / 3779 | 3655 | **+24 %** |
| road tile pool core-s | 1968 | 1691 / 2512 / 1547 | 1917 | -3 % (wide) |
| server PSS mean (MB) | 13068 | 13286 / 13000 / 13368 | 13218 | +1 % |

| Warm | base mean (3) | 01+02 runs | 01+02 mean | change |
|---|---|---|---|---|
| server core-s | 613 | 593 / 609 / 599 | 600 | -2 % |
| drain after the cut (s) | 46 | 44 / 53 / 45 | 47 | none |
| terrain ready median (s) | 56.6 | 55.3 / 56.1 / 54.8 | 55.4 | -2 % |
| road tile median (s) | 65.5 | 63.9 / 65.9 / 65.0 | 64.9 | -1 % |
| server PSS mean (MB) | 7991 | 7995 / 8182 / 7948 | 8042 | <1 % |

**Result on the car route: no effect** on total work, drain time or readiness, cold or warm. The main process does
15 % less (its share of the spec making), but the far-tile pool does 24 % more. On this route the far field is not
fixed work: while the car is held the server has every core, and the far field takes up time the other pools free.
So the total doesn't move. 02 has nothing to do here (no airport near the route). The 01 gain measured on chi-low50
(-13 % core-s) does **not** carry over to a car starting in a dense downtown.

## What this says, and what to try next (car first)

1. The car's real problem on this PC is **time to the first usable world when starting in dense downtown cold**: about 20
   minutes held. Plan making (road grading cell plans) blocks both terrain blocks and road tiles. That is the place to
   work: why one downtown cell's plans take minutes, and why road tiles wait on them for so long.
2. Road-spec making on **fault-marked layers** (3,325 makings in 300 s, one object made 3,380 times) is a second spec
   leak beside the one 01 closes. A fault while downloads are in flight makes every caller make the specs again.
3. Road tile workers go idle mid-job and are restarted (4-6 per cold run), throwing away minutes of work.
4. Warm runs still spend ~600 core-s and ~1 min before terrain is ready: worth a profile (py-spy over a warm replay).
5. The far field takes whatever CPU is free while the car is held. Any saving elsewhere shows up as more far-field
   work, so judge changes on this route by readiness and per-pool core-s, not by the total alone.

## Not verified

- Only one recording and one place (downtown Chicago). The 20-minute hold is from one game run, on one machine (4C/8T),
  with cold downloads included. A builds-cold cache (downloads kept) would separate download time from build time;
  not done.
- No game-side check of 01 + 02 at car speed: the replays have no game.
- Byte identity of the output with 01 + 02 was not checked (as in 01's write-up).
- The far-tile increase with 01 + 02 is explained from the logs (every core while held), not proven with a profile.
- Speed of the recorded drive is the profile's 17 m/s only for its first 36 s. After that the car is held, so this is
  a "car start in dense downtown" baseline more than a sustained drive. A sustained 17 m/s drive would need a warm
  route or a faster server.
