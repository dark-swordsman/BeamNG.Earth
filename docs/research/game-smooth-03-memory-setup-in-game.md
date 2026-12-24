# Game smoothness 3: the smaller server, in the game (2026-12-24)

What the memory switches do to a drive in the game, why both cold 8 GB drives were set back at a bridge, and the result of
`KEEP_SAME_SKIN`. The switches: [server-ram-07](server-ram-07-sharing-road-layers.md) and the notes before it. Labels: **measured**, **code** (read,
not run), **guess**.

## In short

- **Warm, 8 GB: the server's peak falls from 12.3-13.5 to 5.5 GB, and every drive is a little smoother** (74 against 71 fps, p99 26 against 28.5 ms).
  Not all of that has to come from the smaller server: distant trees fill in later there (half as many tree tiles).
- **Auto + switches: peak 9.8-10.3 GB, frames as before.**
- **Cold, 8 GB: the bridge at km 2.07 comes about 36 s later.** Both drives waited for it 16-20 s and were set back once. Not
  luck: for about 30 s neither road process finished a road tile, and the bridge was not even asked for.
- `KEEP_SAME_SKIN` does what it should (no part made twice, 23 % fewer rebuilds) but **fails its test**: no gain in frames over 33 ms that
  stands out from the noise.

## Method

- One PC: i7-7700K (4 cores / 8 threads), 32 GB, RTX 2080 Super at 130 W, BeamNG.drive 0.41.0, server and game together. Commit c59f8727e,
  changes 06 and 07 and the launcher's engine patches on.
- One route: `chicago_street17.json`, 6.48 km at 17 m/s. The test driver places the car, so it can't brake.
- **off**: no memory switch, limit Auto. **Auto**: `BNGE_MAP_RELEASE`, `CIP_LEAN`, `SHARED_TABLES`, `LAZY_TAGS`, `ROADS_SPLIT_KEPT`, `PLACES_BUS` = 1,
  `TRIM_JOB_S=2`, `MEM_CAP_MB=plans=64,dem=64`. **8 GB**: the same without `MEM_CAP_MB`, with `MEM_CAPS`, `MEM_ADMIT`, `SHED_MORE`, `WATCH_LATE` = 1,
  `LAYOUT=fit`, `--max-ram-gb 8`.
- Processes seen: off 3 road, 2 block, 4 far tile (cold), 1 far building; 8 GB 2 road, 2 block, 1 far tile, far buildings in the road processes.
- Warm: a fresh copy each time of a cache settled by earlier drives; no run waited for road plans. Cold: a fresh copy of a cache without this place.
- Every drive reached the end and none went under the terrain. Frame numbers are for unpaused frames.

## Warm

| | off 1 | off 2 | off 3 | Auto 1 | Auto 2 | Auto 3 | 8 GB 1 | 8 GB 2 | 8 GB 3 |
|---|---|---|---|---|---|---|---|---|---|
| fps | 71.5 | 71.1 | 71.1 | 71.5 | 70.5 | 70.6 | 74.3 | 74.0 | 73.5 |
| p99 (ms) | 28.7 | 28.5 | 28.4 | 27.6 | 28.2 | 26.5 | 26.7 | 25.8 | 25.9 |
| frames over 33 ms a minute | 27.7 | 27.0 | 23.9 | 27.1 | 26.3 | 21.3 | 24.2 | 21.5 | 21.8 |
| frames over 50 ms a minute | 7.2 | 8.2 | 8.7 | 7.2 | 8.1 | 5.9 | 6.4 | 5.6 | 5.2 |
| lost ms a minute (mod's record) | 80 | 84 | 69 | 56 | 97 | 60 | 65 | 58 | 34 |
| server memory, mean (MB) | 11395 | 10984 | 11512 | 8651 | 8893 | 8790 | 4843 | 4867 | 5004 |
| server memory, peak (MB) | 12682 | 12311 | 13482 | 9777 | 10285 | 9878 | 5452 | 5507 | 5564 |
| server CPU (core-s) | 1006 | 1009 | 1108 | 1043 | 1061 | 957 | 933 | 927 | 946 |
| least free memory on the PC (MB) | 11185 | 10310 | 9510 | 12689 | 12067 | 12496 | 17232 | 17220 | 17064 |
| road tile, median / p95 (s) | 5.5 / 28.5 | 5.3 / 23.3 | 4.8 / 25.7 | 5.1 / 16.6 | 5.3 / 20.6 | 4.2 / 12.6 | 4.1 / 16.0 | 4.2 / 21.5 | 4.6 / 21.9 |
| paused by the mod's holds (s) | 1.9 | 0 | 7.0 | 17.2 | 4.5 | 3.4 | 0 | 0 | 0 |
| tree tiles in the game, mean from km 0.8 | 711 | 714 | 714 | 720 | 723 | 731 | 344 | 319 | 324 |
| trees in the game, mean from km 0.8 | 7396 | 7312 | 7372 | 7386 | 7366 | 7426 | 7441 | 7376 | 7373 |

Memory is the sum of the server's processes (PSS). Three more "off" drives (section "KEEP_SAME_SKIN") had 71.4 / 70.8 / 69.8 fps, so all six are below
all three 8 GB drives.

**Measured:** at 8 GB the tree tiles start at about 170 and reach 640 near the end; off, they are at 450 after 45 s. The number of trees is the same.
Shadows cost 2.6 against 3.2 ms a frame. **Guess:** part of the 3 fps is far trees not there yet. A comparison standing still, once both have loaded all, would tell.

## Cold

| | off 1 | off 2 | 8 GB 1 | 8 GB 2 |
|---|---|---|---|---|
| fps | 73.7 | 74.6 | 79.7 | 80.8 |
| p99 (ms) | 28.8 | 29.1 | 22.4 | 23.6 |
| frames over 33 ms a minute | 26.7 | 28.1 | 17.0 | 17.1 |
| frames over 50 ms a minute | 5.9 | 6.8 | 5.3 | 3.9 |
| lost ms a minute (mod's record) | 101 | 128 | 157 | 101 |
| server memory, mean / peak (MB) | 14214 / 16013 | 14049 / 15618 | 6310 / 7210 | 6091 / 6931 |
| server CPU (core-s) | 1899 | 1883 | 1671 | 1657 |
| least free memory on the PC (MB) | 7481 | 7909 | 15548 | 15884 |
| most swap used on the PC (MB) | 9278 | 9257 | 3876 | 3968 |
| terrain block, median / p95 (s) | 15.5 / 112 | 13.7 / 111 | 8.5 / 99 | 12.1 / 98 |
| road tile, median / p95 (s) | 7.6 / 43.8 | 7.4 / 35.6 | 6.7 / 35.2 | 7.1 / 35.0 |
| waits for road plans: number, longest (s) | 10, 84 | 13, 82 | 7, 72 | 5, 77 |
| paused by the mod's holds (s) | 89 | 95 | 81 | 83 |
| far tiles in the game, mean from km 0.8 | 371 | 417 | 163 | 186 |
| **set back by the deck guard** | 0 | 0 | **1** | **1** |

The higher cold fps is not proof of a gain: fewer than half the far tiles were there to draw.

## The bridge at km 2.07

Road tile g17_33631_48711, State Street over the river. Seconds from the start of the drive (**measured**, server log and driver samples):

| | off 1 | off 2 | 8 GB 1 | 8 GB 2 |
|---|---|---|---|---|
| asked for (car at m) | 142 (1291) | 151 (1290) | **191 (2042)** | **177 (1852)** |
| work began | 151 | 164 | 204 | 207 |
| ready | 170 | 179 | 209 | 212 |
| time in work (s) | 19 | 15 | 6 | 5 |
| car first at the river (m 2065) | 218 | 225 | 193 | 191 |
| spare time | 48 early | 46 early | **16 late** | **21 late** |

- The tile is ready 36 s later on average. The car is also there 30 s sooner, because the off drives were held longer for ground blocks before it.
  With the 8 GB drives' arrival time, the off tiles would still have been 12-24 s early. So not only luck, but two drives each.
- The build itself is faster at 8 GB. All the delay is before it.

**Why.** From 146 to 176 s (first drive) and 134 to 165 s (second), no road tile was finished (**measured**).

1. The server asks for at most four road tiles at a time (`BUILD_PER_POSE`, **code**). In both drives four waiting tiles held all four places throughout
   the gap, so nothing new was asked for (**measured**). Three and two of them had been sent before and only wanted their skin again. Off, the four places are
   nearly always full too, but the bridge had got one of them before the like happened there.
2. Those tiles waited because both road processes were busy with something else (**measured**: 125-175 % CPU, no road tile
   finished). Off has such stretches too, 16-20 s long, but with a third process: the bridge tile was being built in it during one of them.
3. What the something else was: the log doesn't say. The gap starts within 2 s of the first road-sign job (**measured**), and graphs for the driving AI arrive in it. Both
   run in the road processes, one job each at a time, and a graph holds its process for the whole build (**code**). With `LAYOUT=fit` the far buildings run there too
   (**code**). That these filled both processes is a **guess**.
4. The lane that puts a bridge ahead of other tiles did not help: it only ranks tiles for a free place, and it is off while ground is being built (**code**),
   which on a cold drive is nearly always.

Not the cause: memory. The server was at 6.2-6.4 of 8 GB just after, with no caches dropped and no process replaced (**measured**). The caps are not the reason for the
wait before the build. Job admission only concerns far tile jobs (**code**).

**What a player would notice.** The driver can't brake, so the guard paused the game 16-20 s, let go as the tile came, and the car rolled into the gap before the deck was solid
(see [game-smooth-02](game-smooth-02-bridge-and-resends.md)). A real car is braked to a stop 12 m before the gap and waits (**code**). So: a stop of up to 16-20 s before the bridge, probably no fall
(**guess**). Only on a first visit; no warm drive was set back.

### Smallest fix (not built)

One extra place for a bridge on the car's way: when the four are full, a tile in the scheduler's `deck_first` list may still be asked for (one at a time), and the bridge lane may name it
while ground is being built. Order of work only, so the same output; about ten lines, behind a switch.

- Expected (**estimate**): asked for at about 160 s (30 s ahead, the lane's reach), it starts when the gap ends (165 / 176 s) and is ready 5 s after, behind the tiles already waiting: about 175-185 s,
  against the car's 191-193 s. Early by 5-15 s, not by much.
- It does not remove the 30 s gap. If a trace shows signs and graph together, the next step is to let only one such job run at a time while road tiles wait.
- Instead, a third road process: about 1 GB more (road process peak 0.99 GB), too much for 8 GB.

Before building it: one cold 8 GB drive with the job trace on (`BNGE_JOBTRACE=<folder>`, read with `tools/jobtrace_report.py`) names every job in the gap.

## KEEP_SAME_SKIN

Warm, no memory switches, alternating.

| | off 1 | off 2 | off 3 | on 1 | on 2 | on 3 |
|---|---|---|---|---|---|---|
| frames over 33 ms a minute | 29.8 | 27.6 | 23.6 | 27.1 | 27.9 | 23.0 |
| frames over 50 ms a minute | 7.6 | 8.8 | 6.7 | 7.3 | 7.0 | 5.3 |
| fps | 71.4 | 70.8 | 69.8 | 68.4 | 70.8 | 71.6 |
| p99 (ms) | 28.9 | 28.1 | 28.2 | 28.7 | 27.5 | 26.6 |
| rebuilds a minute | 8.7 | 8.4 | 8.7 | 6.5 | 7.0 | 6.4 |
| skins kept | - | - | - | 296 | 299 | 302 |
| after 15 s: frames over 33 ms beside a rebuild | 59 | 58 | 58 | 44 | 49 | 43 |
| after 15 s: all other frames over 33 ms | 109 | 95 | 73 | 113 | 112 | 83 |

- The rule was "falls in all three pairs". Pair 2 rose (27.6 -> 27.9), so **it fails**.
- The log run explains it: no part arrived unchanged, so the switch works. Of its 43 rebuilds 23 were for trees, 18 for colliders made as the car came nearer, 2 for new tiles. Those have to run anyway.
- About 12 rebuilds a drive go, and with them about 13 frames over 33 ms: 2 a minute, in every pair. The other slow frames change by up to 36 between drives with the same settings,
  and here happened to be more with the switch on. So the gain is real but too small to feel.
- Keep the switch, off. It saves work (about 300 skins a drive not made again), it is not a smoothness fix.

## What this proves and what not

- Shown here, on this PC and route: the memory saved, that a warm drive's frames are no worse at 8 GB, that the bridge was late in both cold 8 GB drives and where the time went.
- Not proven: that the smaller server itself makes the game faster (far trees and far tiles come later); that the bridge is late every time (two cold drives each); which jobs filled the
  road processes.
- Not tested: another PC (more cores would shorten the gap, fewer would lengthen it), another city, another speed, a player who brakes, a visual comparison.
