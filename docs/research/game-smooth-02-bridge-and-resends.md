# Game smoothness 2: the bridge at km 2.07, and road skins sent again (2026-12-24)

After the first game experiments ([game-smooth-01](game-smooth-01-whats-left.md), section 7). Same machine, route and method as
[flight-perf-car-frames](flight-perf-car-frames.md); changes 06 and 07 on in all runs.

## In short

- **Most of that batch is not valid past km 2.07.** After the State Street bridge our test driver put the car 180 m under the
  city and drove on there, or the car's physics blew up. It is a fault of the driver, not of 06, 07 or the engine patches. Fixed.
- Only the first 2.03 km can be compared. There **the launcher's engine patches cut frames over 50 ms from about 12.6 to 3.6 a
  minute** (5.4 to 2.3 without the physics bursts, which an unsettled cache adds to). `AHEAD_LEAD_S` 20 and 30 and `refreshhold` show no effect.
- The batch's cache was not settled: 10 or more waits for road plans in each measured run looked at, none in the settled runs of 12-22.
- **Every road skin part sent again was byte for byte the one the mod had** (about 150 each of walk, walkcol, road and puddle a
  drive). `roads.KEEP_SAME_SKIN` (new, off) keeps it. Expect fewer 20-40 ms frames, not many fewer 50 ms ones.

## 1. Why the car was thrown

Measured (driver samples, game logs, rebuild log), in order:

1. The plans of the two cells at the river are late, so the road tile with the bridge is late.
2. The mod's deck guard holds the car 8-9 m before the gap for 11-12 s.
3. The tile's record arrives and the guard lets go at once. The deck comes in 27 pieces; they turn solid in two collision rebuilds, the
   second about 1 s later. At 17 m/s the car is in the gap by then (ground 182 -> 175 m).
4. The guard's rescue sets the car back on the bank. The driver took over the position but kept the river bed as its last ground
   height. Its next ray for the ground started under the bank's terrain and hit something at z = 0. The car was put there.
5. This repeats 8-9 times, then the car drives on at z = 0.2. In four drives physics blew up right after the first set-back
   ("vehicle unstable").

What clears our changes: runs c1 and c3 of 12-22, with 06 and 07 off, have the same nine set-backs. The four drives thrown had patches both
on and off. `mod/tests/test_drive_driver.lua` reproduces step 4 (car at 0.6 m instead of 100.6 m) and passes with the fix.

Not known: what the surface at z = 0 is. Not yet checked in the game: the fix.

The guard calling a tile ready before its deck is solid is the mod's own behaviour. A car that braked to a stop has 8-12 m to cover from standstill,
about 2 s, so it should be fine (estimate). A car held by the pause at speed, as here, can fall and is set back. Possible
later change: "missing" until the deck's colliders are in a rebuild. Not built.

### Runs affected

- This batch: whole and valid are only base1, poff3 and warmup2.
- 12-22: cold runs c1, c3, cr2, cr3 from km 2.06. Clean: c2, cr1 and every warm run.

## 2. What the first 2.03 km say

Measured, from 15 s in, car above ground in all runs:

| | patches on (9 drives, 16.2 min) | patches off (3 drives, 5.4 min) |
|---|---|---|
| fps | 75-85 | 73-76 |
| p99 (ms) | 21.8-25 | 26.7-29.3 |
| frames over 50 ms a minute | 1.1-6.7 | 9.4-14.6 |
| lost ms a minute | 37-201 | 317-503 |
| block swaps over 50 ms: a minute, mean ms, lost ms/min | 1.17, 59, 10.5 | 2.96, 91, 120 |

(on: the patch test's own three, base and refreshhold, three each)

Much of the "off" loss is physics bursts (275 of about 425 lost ms a minute, on: 70 of about 100), and in two of the three "off" drives
nearly all of those followed a hold, which a settled cache doesn't have. Without the physics frames the patches still cut frames over
50 ms from 5.4 to 2.3 a minute and lost time from about 150 to 34. That is the safer figure until the runs are repeated.

| over 50 ms a minute, per drive | 1 | 2 | 3 | rebuilds a minute |
|---|---|---|---|---|
| base | 5.5 | 1.7 | 2.8 | 9.4 / 14.4 / 13.4 |
| AHEAD_LEAD_S 20 | 2.2 | 1.7 | 0.6 | 13.8 / 12.7 / 13.3 |
| AHEAD_LEAD_S 30 | 6.7 | 2.2 | 3.3 | about 13.6 |

With the patches on, the largest cause left there is physics (about 70 of 100 lost ms a minute). In 12 patched drives 55 % of its lost
time falls within 4 s of the mod letting go of a held car. Settled runs have no holds, so that part should go with a settled cache.

## 3. The rebuild log

Two drives (log1 / log2), whole, the later part under the city:

- 88 / 79 collision rebuilds. Nearest reason: an unchanged part sent again 39 / 37, trees 24 / 21, new tiles 18 / 13, driving nearer 6 / 6, other 1 / 2.
- Only 3-4 a drive had nothing but unchanged parts in them. The others would still run, some later or merged.
- Frames over 33 ms beside a rebuild whose nearest reason was an unchanged part: 28 of about 137, 21 of about 102. So **at most about 20 % of
  the frames over 33 ms** could go. Lost time over 50 ms in those rebuilds: 47 / 13 ms a drive, a small part.
- Why they are sent (code): a tile built with some source still missing is "short" and built again after 3, 6, 12 ... s. Its skin goes
  again even when identical, up to twice (`SKIN_SAME_RESENDS`) and once more when the tile is whole, because the mod never says
  that it failed to apply one. The mod's `onSkin` makes every mesh and collider again each time.

## 4. The switch

`require("beamngEarth/roads").KEEP_SAME_SKIN = true` (off by default, can be set in the running game). `roads_skin` now carries `h`, the digest the server
already had of the skin's description and files. With the switch on, a skin with the digest, anchor and cliff setting of the one there is left alone,
if each of its parts exists or is queued. If one is missing, all is made again as before, so the resends still repair a failure.
What the player sees is meant to be the same. Tested under stubs only (`mod/tests/test_roadgeo.lua`), not in the game.

## 5. Next runs

One drive counts only if it reaches the end, was never set back, never went under the terrain (`groundSinks`, now a failure in
`tools/drive.py`) and its server waited for no plans.

1. Warm drives until one waits for no plans.
2. `KEEP_SAME_SKIN` off / on, three drives each, alternating. Look at rebuilds a minute, frames over 33 ms, p99, skins kept. Keep it
   if frames over 33 ms fall in every pair; a gain in frames over 50 ms is not expected to show.
3. If there is time: patches off, three whole drives, against the "off" runs of 2.
4. The cold comparison of change 06 again.
