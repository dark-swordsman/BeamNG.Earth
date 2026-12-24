# Car frames: what makes them spike while the world loads (2026-12-22)

Where a car player's slow frames come from on a drive through downtown Chicago, warm and cold, and what each one costs.
The two fixes it led to: [06](flight-perf-06-one-photo-rebind.md) and [07](flight-perf-07-water-near-bores.md).

> **Correction (2026-12-24): most cold numbers here are not valid past km 2.06.** In c1 and c3 (and cr2, cr3 of
> [06](flight-perf-06-one-photo-rebind.md)) the test driver went on under the terrain after the State Street bridge; that is where the
> "higher fps because less scenery is there" came from. Only c2 and cr1 are whole cold drives. The warm runs are fine.
> See [game-smooth-02](game-smooth-02-bridge-and-resends.md).

## In short

- **Warm: 13.0 frames over 50 ms a minute, cold: 9.4.** The game's normal frame is ~13 ms. The rest of the time the drive
  is smooth: p99 is 25-28 ms.
- Nearly all spikes are single jobs done whole in one frame by the mod, or an engine rebuild the mod asked for. They
  are not the sum of the mod's steady work (about 2.2 ms a frame).
- Top causes, by milliseconds over 50 lost a minute:
  1. **Block swap** (new ground loaded): ~100 warm and cold. One engine call; no small fix found.
  2. **Water guard** (rivers recomputed around tunnels): ~86 warm, ~12 cold. Fixed by 07. Only where tunnels and water
     are near each other.
  3. **Ground photo refresh**: ~48 warm, ~86 cold. Fixed by 06. Everywhere.
- Just behind: road and building objects plus the collision rebuilds they need (~60 warm), and physics bursts after the
  mod has held the car (~56 cold).

## Method

- Machine: living room test PC (i7-7700K 4 cores / 8 threads, 31 GB, RTX 2080 Super at 130 W, 2560x1440, BeamNG.drive
  0.41.0), server and game on the same PC, dev from source. `BNGE_LIDAR_PLAN_WAIT=30` in every run (change 05), so the start doesn't stall.
- Route: `tools/perfcap/profiles/chicago_street17.json`, 6.48 km along real streets (State St north, Clark St south) at
  17 m/s. A kinematic test driver steers, so the car goes the same way at the same speed each time.
- Warm: a fresh copy each run of one cache that has seen the whole route twice. Cold: a fresh copy of `base`. Time of day and
  weather fixed. A flight add-on installed on that PC was unloaded (it costs ~0.65 ms a frame).
- Counted: frames while the game runs. Paused time (the mod's holds), harness frames and the first 15 s are left out.
- Cause: the mod's own record of each frame over 50 ms (its parts and the engine's phases for that same frame), plus timed
  wrappers around the terrain operations and the server message behind a slow frame (`perfcap`). The mod's profiler window
  was never open. Own cost of the capture: 0.08-0.11 ms a frame.
- **Which clock.** Spikes are whole frames, from the mod's record: the engine's phases for a frame add up to it. The
  capture's own `frames_moving` runs from one `onPreRender` to the next, so it cuts a spike with slow Lua *and* slow drawing
  in two and shows less lost time (226 instead of 311). Only p99 and "over 33 ms" below come from it.
- "Lost" = the sum of (frame ms - 50) over frames above 50 ms, a minute.
- Fps understates changes: the mod's frame pacer waits (~2.3 ms a frame here) to even frames out.

## Baseline (nothing switched on)

| | warm: mean (w1 / w2 / w3 / w4) | cold: mean (c1 / c2 / c3) |
|---|---|---|
| frames over 50 ms a minute | **13.0** (13.4 / 13.0 / 13.1 / 12.4) | **9.4** (10.3 / 8.5 / 9.5) |
| frames over 100 ms a minute | 1.2 (1.2 / 1.4 / 1.2 / 0.9) | 2.2 (2.4 / 2.3 / 2.1) |
| lost ms a minute | **311** (318 / 321 / 332 / 275) | **301** (334 / 270 / 299) |
| worst frame (ms) | 137 (130 / 139 / 147 / 131) | 173 (190 / 191 / 139) |
| frames over 33 ms a minute | 28.3 (27.7 / 29.2 / 28.7 / 27.4) | 25.4 (28.9 / 23.2 / 24.2) |
| p99 (ms) | 25.6 (25.1 / 26.0 / 26.1 / 25.4) | 27.3 (28.2 / 28.0 / 25.8) |
| game paused by the mod's holds (s) | 0 / 0 / 0 / 0 | 136 / 111 / 125 |

w1-w3 ran alternating with change 06's runs, w4 with 07's, two hours later: 14 % less lost time than w1-w3, which agree within 4 %. Cold is
looser (-10 / +11 %): which frames are drawn while things are still missing varies (fps 92 / 76 / 91). Cold has a higher
fps than warm (warm: 72) because less scenery is there to draw.

## Causes

Per minute of driving. Mean of the runs above.

| Cause | warm: number, mean ms, lost ms | cold: number, mean ms, lost ms |
|---|---|---|
| **Block swap** | 2.8, 86, **100** | 2.5, 92, **104** |
| **Water guard** (messages `roads_tile` + `roads_drop` + `sea`) | 5.7, 60-67, **86** | 0.8, 57-68, **12** |
| **Ground photo refresh** (`block_base`) | 0.8, 107, **48** | 1.6, 105, **86** |
| Road and building objects made (`roads.update`) | 2.3, 71, 50 | 1.1, 69, 19 |
| Physics (`PhysicsAndVLUA`) | 0.6, 65, 11 | 2.7, 71, 56 |
| Shadows and reflections alone (engine) | 0.5, 80-94, 13 | 0.3, 69-143, 18 |
| The rest | | |

- **Block swap.** 19 a drive. The frame is ~46 ms of Lua, ~24 ms of shadows, ~12 ms of render. Timed step by step
  (standing still, a copy of the block): setting the terrain block's `terrainFile` is 36-37 ms by itself, every other step under
  0.05 ms. It is one engine call that loads the whole block and can't be split from Lua. Ideas, not tried: smaller blocks
  (each swap cheaper, more of them), or a second terrain block loaded while hidden, then shown.
- **Water guard.** Whenever a road tile with a tunnel comes or goes, the mod recalculates every river and water tile against
  every tunnel piece. Probe lap: 34 + 29 such changes and 13 `sea` messages, 27-33 ms on average and up to 65 ms, of which
  ~80 % is the rivers. Chicago is a bad case: 18 rivers with ~490 points against up to 578 tunnel pieces. A city without
  tunnels near water pays nothing. Not measured elsewhere.
- **Ground photo.** When a block's full photo is ready, the mod points each of the block's ground layers at it and makes the
  engine rebind after each: 10 layers x ~7.5 ms. One rebind does the same job.
- **Road objects and collision rebuilds.** About 54 collision rebuilds a warm drive. All 36 physics spikes of w1-w3 are within
  four frames of one, and two thirds (38 of 56) of the frames where `roads.update` took over 15 ms are at one too. So a
  rebuild costs ~20 ms in the mod's call and ~15-30 ms in the physics step around it. The others are single big meshes, up to ~120 ms.
  Rule 3 of the guide already says to avoid rebuilds in a loop; joining more of them together is the thing to try next.
- **Physics after a hold (cold).** Bursts of up to 10 frames of 50-100 ms. 48 of the 62 in c1-c3 come within 200 frames
  after a block swap, which is what ends a hold. So they belong to the server being late, not to normal driving. How much is
  the engine catching up and how much the test driver was not separated.

### Per frame, not spikes

Engine phases, warm, ms a frame: Lua 3.0, render 2.9, `LuaPre` 2.3 (mostly the pacer's wait), shadows 2.2, present 1.6,
everything else under 0.3 each. Waiting for the GPU: 1.6. So the frame is mostly CPU bound at this resolution.
Of the Lua, the mod's parts are: roads 0.72, sea and trees 0.52, its garbage collection steps 0.34, messages 0.27, far field
0.11, world 0.08, the rest ~0.1. No single per-frame part is worth more than ~0.7 ms, so the spikes come first.
Garbage collection made no spike of its own in these runs (`LuaGC` 0.16 ms a frame).

## The test car's NaN

The last game run (change 05) ended with the car's velocity becoming NaN. **It was the test driver, not the mod.** The old route
(`chicago_car17`) is straight lines drawn by hand, which pull the car through poles and buildings: 120 heading
corrections in that run, each a collision, until the engine logged "Instability detected" for the vehicle.
On the street route there are 1-11 a run. A second false alarm looked the same: when the mod's guard set the car back on the road, the driver took
the jump for a blow-up. It now follows the set-back (`7c1f93085`). All 20 laps since then reached the end.

## Not verified

- One city, one car, one PC. Other places will order the causes differently; Manhattan's earlier single run showed the same
  photo and swap spikes.
- A real player: traffic, other mods, own steering, the profiler window, BeamMP.
- What the engine does in the shadow time that follows a swap or photo.
