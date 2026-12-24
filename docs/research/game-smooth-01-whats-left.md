# What still stops the world from rendering smoothly at car speed

2026-12-23. Code read on this branch at `67159cac7`. No game run was made for this note: every measurement is from
runs already recorded, or from the older probe notes in this folder.

- **MEASURED**: from recorded runs; the method is given.
- **CODE-READ**: from the source; file and line are given.
- **ESTIMATED**: arithmetic, shown. Not a measurement.

Runs used: Chicago street route, 17 m/s, the test PC (Linux, game 0.41.0), recorded with `tools/perfcap` on
2026-12-22. Warm base w1-w4, warm with change 06 wr1-3, warm with 06 + 07 wb1-3, cold base c1-3, cold with 06 cr1-3.
"Lost ms/min" is the time spent beyond 50 ms in frames over 50 ms, per minute of driving (as in
`flight-perf-car-frames.md`), so an 83 ms frame loses 33. A 45 ms frame loses nothing by this count, though a player may still
feel it. The first 15 s are left out. Lua files are in `mod/beamng_earth/lua/ge/extensions/beamngEarth/`.

## Short version

1. **The baselines so far are not what a player gets.** They ran without the project's engine patches (terfast,
   texkeep, dtsmooth), which the launcher turns on and our test script does not. These patches target the largest
   remaining spike, the block swap. Rerun the baseline with them before changing any code.
2. With 06 + 07 on, about 145 lost ms/min remain (warm). Block swaps are 92 of them, collision rebuilds 37, and two
   one-off shadow and reflection spikes 15. Photos are nearly gone.
3. The best mod-side work is fewer collision rebuilds, then keeping a refresh swap out of a busy frame. The best
   server-side work is not sending the same road tile up to four times.
4. Server load has a small link with frame time: +0.8 ms a frame while the server's load boost is on. That is a
   correlation, not proven cause. RAM caused no spike we can see on this PC.

## 1. The baselines ran without the engine patches

What the patches do (`tools/gcpatch/README.md`; the numbers are that file's, from other PCs, not ours):

| patch | what it saves | README numbers |
|---|---|---|
| terfast | divisions in the three scans of every sample when a `.ter` loads | Windows, 1024² at 1 m: swap call 53.0 to 30.7 ms, swap frame 65.7 to 46.0, frames over 50 ms 10.9 to 6.2 a minute |
| texkeep (Linux only) | repacking the terrain textures at each material rebuild | swap frame 42.1 to 33.1 ms median, p90 75.9 to 49.8; photo refresh 83 to 58 ms |
| dtsmooth | catch-up physics after a slow frame; it also replaces the mod's Lua frame pacer | game speed p95/p99 1.23/1.37 to 1.11/1.16 |

Why I say they were off in our runs:
- CODE-READ: the launcher preloads the patch library (`launcher.py:2164-2191`). Our test script starts the game through
  Steam and the server through `start.py`, with no preload.
- MEASURED: the patches' status files on the test PC (`temp/beamngEarth_*.txt`) were last written on 2026-12-16, by a
  launcher session. The runs are from 2026-12-22.
- MEASURED: the Lua frame pacer ran (LuaPre 2.33 ms a frame). It runs only where dtsmooth is not applied.

The game build is the same one the patches found all their signatures in on 12-16, so they should work there.

ESTIMATED effect on our numbers, if the README ratios carry over:
- terfast: swap Lua 37 x (30.7 / 53.0) = ~21 ms.
- texkeep: swap render 12.6 x (7.7 / 13.5) = ~7 ms.
- Swap frame 83 - 16 - 6 = ~61 ms, so the time beyond 50 ms falls from ~33 to ~11 ms a swap: 2.75 swaps a minute x 11 =
  ~30 lost ms/min against 92 now. Swaps differ in size and some fall below 50 ms, so call it ~35, not a precise figure.
- The pacer's 2.3 ms a frame may go. It is a sleep, so part of it may come back as waiting elsewhere.

What this does not undo: 06 and 07 were compared with both sides unpatched, so those comparisons stand. The size of
06's gain for a launcher player on Linux may be smaller, because texkeep already makes a photo rebind cheaper.

## 2. What is left, ranked by lost time

MEASURED, wb1-3 (warm, 06 + 07 on), 19.7 minutes, frames over 50 ms:

| rank | cause | per min | mean frame ms | lost ms/min | where the frame goes |
|---|---|---|---|---|---|
| 1 | block swap, following the car | 2.44 | 83 | 79.9 | Lua 44, shadows 23, render 13 |
| 2 | collision rebuild | 2.49 | 65 (max 98) | 36.7 | Lua 27, physics 27 |
| 3 | block swap, `terrain_refresh` | 0.31 | 89 | 11.9 | as 1, shadows 33 |
| 4 | reflections alone | 0.20 | 94 | 9.0 | same place in all 3 runs, t = 131 s |
| 5 | shadows alone | 0.15 | 90 | 6.1 | same place in all 3 runs, t = 35 s |
| 6 | photo rebind (after 06) | 0.10 | 51 | under 1 | Lua 8-10, shadows ~36 two frames later |

- **Swaps.** 19 in each warm run: 17 follow moves and 2 refreshes. The call takes 36-46 ms, median 38. The frames
  after it are normal again (median 14 ms), so a swap is one bad frame, not a run of them.
- **Rebuilds.** 55-58 in a run, 8.6 a minute; about 13 a run pass 50 ms. Many more sit between 33 and 50 ms: the
  roads part takes 15 ms or more in 6.3 capture bins (100 ms each) a minute, and in 85 % of those the worst frame passes 33 ms.
- **33-50 ms band.** 10.6 bins a minute. Roads lead 4.6, no mod part above 6 ms 2.6, net 1.2, world 1.1, navgraph 0.5,
  sea and trees 0.3, far field 0.2.
- **Lua garbage.** 117-184 MB a minute, about half of it ours. No spike over 50 ms was blamed on it. It costs
  0.15 ms (engine) + 0.44 ms (the mod's paced collection) a frame. It matters less than the counts suggest.

For comparison, before 06 + 07 (warm): follow swaps 89, waterguard 86, rebuilds 61, photos 45, refresh 12.
Cold base: follow swaps 104, photos 86, physics bursts after the car was held 53, rebuilds 16, shadows 14,
waterguard 12. Cold runs also held the car for 111-136 s waiting for ground: there, late data is the real problem.

Start of a session: one 1.1-1.4 s frame at the teleport (Lua 0.9-1.2 s, garbage collection 0.11-0.15 s).

## 3. From socket to screen

Common path, CODE-READ. `net.lua` reads up to 64 x 64 KiB a frame and decodes at most 512 KiB of JSON a frame (more
with a backlog). `core.lua:1340` then handles messages for up to 4 ms a frame. Types on the **urgent** list
(`core.lua:1347`: terrain_ready, terrain_refresh, block_base, deck_spans, status and more) skip both limits.
`governor.lua` gives streaming work 2 ms a frame (6 when due, 8 loading, 30 behind the cover), and gives heavy steps
quiet frames around them.

| data | form on arrival | engine call | sliced? | cost |
|---|---|---|---|---|
| terrain block | `.ter` file path | `terrainFile` + `postApply` (`terrain.lua:601-641`) | no, one call | 36-37 ms standing, ~all in `terrainFile` |
| terrain refresh | same | same, run inside the message handler (`core.lua:1808`) | no, and no heavy slot | same |
| photo | image file path | material rebind (`terrain.lua:677`) | no; one rebind with 06 | ~8-10 ms + a shadow redraw |
| road tile, skin | JSON, inline or file | one TSStatic per `.cdae` part | between parts; one part cannot be split | warm part 0.017 ms, cold 1.3 (max 20; one very large part ~85-120) |
| road and building collision | `.cdae` | `be:reloadCollision()` (`roads.lua:3366`) | no, rebuilds the whole world | mean 65 ms in the spikes |
| trees, furniture | flat JSON arrays | Forest items | yes, 250 items a frame | 1-3 µs an item |
| far field, far buildings | `.cdae` + DDS | TSStatic | yes, between tiles | ~3 ms a cold tile |
| water | JSON | River objects | yes, between objects | small after 07 |
| traffic graph | JSON | `map.reset` (`navgraph.lua:657`) | prepared in slices, applied in one call | ~15-20 ms |

What the server repeats, MEASURED from the server logs of warm runs:
- Road tiles are built and sent more than once: 113 builds for 82 tiles in wb1 (up to 4 times), 102 for 71 in wb2.
- About 450 skins a run, ~4 per tile build.
- 60-68 thousand forest items made in a run and nearly as many removed, for ~9,000 alive at the end. Driving accounts for
  some of this. The split between "left behind", "changed solidity" and "tile resent" was not recorded.

CODE-READ: `roads.py:18165-18205` skips a skin that is identical to the last, but only under some conditions. When a
skin does arrive, `roads.lua:1354 onSkin` makes every part again, with new colliders, even if one part changed.
New colliders mean another rebuild.

## 4. Costs in every frame

MEASURED, wb1, ms a frame (72.8 fps, p50 13.1, p99 24.3):

- Engine: Lua 2.93, render 2.89, LuaPre 2.33 (the pacer's sleep, see section 1), shadows 2.17, present 1.56,
  other render 0.54, physics 0.21, ticking 0.17, file watchers 0.14 (now and then 4-6 ms).
- Mod parts: roads 0.72, sea and trees 0.47, paced garbage collection 0.44, net 0.18, far field 0.11, world 0.08,
  draw 0.07, player 0.04. Sum 2.1 ms. perfcap itself 0.10.

This is an average over a drive that is always loading. The cost when parked with nothing arriving was not measured
separately. With a frame budget of 16.7 ms these costs matter less than the spikes.

## 5. Does server pressure reach the frame?

MEASURED, seconds with no spike, 10 warm runs, grouped by the server's own log of its load boost:

| | seconds | mean frame ms | engine CPU ms | server CPU | seconds with a spike |
|---|---|---|---|---|---|
| boost off | 2,240 | 13.44 | 11.92 | 175 % | 13.3 % |
| boost on | 1,270 | 14.21 | 13.80 | 349 % | 20.2 % |

Cold (6 runs): 12.03 against 12.49 ms.

- **Not proof of cause.** The boost is on when new ground is arriving, and new ground also gives the game more to do.
  The test in section 7 separates them.
- On this 4-core, 8-thread PC the boost takes the server from one core to two, about 14 times a run.
- RAM: at least 11 GB stayed free, and no spike lines up with memory. This says nothing about a 16 GB PC.
- Late blocks: a block was ready in 3.6 s median, 29 s at p95. Warm runs never held the car. Cold runs held it for
  111-136 s. Lowering the server's memory must not make this worse: watch it in every memory experiment.

## 6. Ideas, ranked by lost frame time

Savings are ESTIMATED unless marked. "Exact" means the same picture and the same ground.

### A. Measure with the patches on (first; no product code)
- Wasted now: we may be tuning a cost players no longer have.
- Change: test script only. Build `tools/gcpatch/build.sh` and start the game with it preloaded, as the launcher does.
- Saving: swaps 92 to ~35 lost ms/min for the test, nothing for players who have it already. Exact. Low effort.
- Proves or kills it: 3 runs with and 3 without. Status files must be fresh and say applied.

### B. Fewer collision rebuilds
Rebuilds are global: each costs the same whatever is new, so the count matters.
1. **Build colliders further ahead.** `roads.AHEAD_LEAD_S` exists and is 0 (`roads.lua:237`). At 17 m/s, 30 s gives
   510 m of reach against 320. From the rule in the code comment, the interval is about (reach - needed reach) / speed:
   (320 - 71) / 17 = 15 s against (510 - 71) / 17 = 26 s. This covers only the rebuilds caused by driving, whose share is
   unknown. Each rebuild also gets dearer, with more meshes in it. Saving: up to ~15 of 37 lost ms/min. Exact.
   Effort none. Risk: larger rebuilds cancel the gain. Test: `PRE_LUA` sets it to 20 and 30.
2. **Do not remake unchanged parts.** The server adds a hash for each skin part, and `onSkin` keeps objects whose hash
   and place match. Saving: up to a third of rebuilds if resends cause them (31 of 113 builds were repeats = 27 %).
   Also saves decode, drawing and garbage. Exact. Medium effort. Risk: a part wrongly kept, so hash all its inputs.
   Kill test first: log how many arriving parts are byte-identical to the one shown.
3. **Build a tile once.** Find why the server builds tiles 2-4 times, and wait for the last input where it is seconds
   away. Saves server CPU too. Risk: a tile appears later. Overlaps with 2; do 2 first.

### C. Cheaper swaps
1. **Refresh through the heavy slot, joined with a near follow move.** A refresh commits inside the message handler. If a follow
   move is due within a few seconds, the refresh is wasted. Saving: up to 12 lost ms/min if both refreshes in a run
   could be joined; likely less. Final ground is exact, the graded block shows a little later. Low effort. Risk: the
   car drives on ungraded ground for longer, so never delay it near the car's road.
2. **512² samples at 2 m, same width** (already the Low and Medium presets). A quarter of the samples. Older probes:
   512² 10-15 ms against 26-38 for 1024². Swap call saves ~25 ms, so ~2.75 x 25 = ~69 lost ms/min at most. **Visibly
   coarser ground, not exact.** A player's choice, not a default. It also shrinks server work on blocks.
3. **512² at 1 m, 512 m wide.** The same cost cut with full detail near the car. But it needs a new block size in the
   lattice, follow, guard and server; about twice the moves; and the coarse far field starts at 250 m. High effort and
   risk. Only if A leaves swaps on top.
4. **Longer hops at 1024².** Fewer moves, less margin before the edge. 20 % fewer moves would be ~18 lost ms/min.
   Exact ground, but the detail border comes nearer behind or ahead. Risk: cold drives hit the edge guard.
5. **No terrain shadow in the swap frame.** Removes ~23 ms a swap (an older probe: the spike went in 8 of 8 swaps), so
   2.75 x 23 = ~63 lost ms/min at most. **The terrain's shadows vanish for one frame.** Likely unseen in flat Chicago at noon,
   seen in hills at a low sun. Trivial effort. Needs dark's eye.

Ruled out: a second, hidden terrain block loaded in advance. The probes of 2026-10-10 and 2026-10-12 show that only the
first block collides and that a hidden one cannot be prepared safely. The suggestion in `flight-perf-car-frames.md`
should be dropped.

### D. Cheaper collision rebuilds
1. **Smaller collision meshes.** One Chicago session had, in unique collision files: buildings 54,642 + 19,736
   triangles, bus and rail stops 6,143 and rails 33,062, bridge decks 28,583, tunnels 29,920 (MEASURED by counting the files).
   Building meshes include bottom lids no car can touch. An older Deck fit gives 4.4 ms of Lua per MB of unique mesh and
   0.19 ms of physics per 1,000 triangles. Halving the rails and tunnels (31,500 triangles, ~0.9 MB) = ~4 + 6 = 10 ms on a
   Deck, if all were loaded at once, which they are not. Saving here: a few ms a rebuild. The picture is exact,
   collision changes slightly except for the lids. Medium effort.
2. **Other forms of the call.** The stock game calls `be:reloadCollision(false, true)` and `(false, false)`, and the
   program holds the name `reloadStaticCollision`. What they do is **unproven**. A ten-minute probe could show a
   cheaper mode, which would beat every other idea in B and D. High chance of nothing.

### E. The 20-40 ms frames
- Split the largest road and building meshes on the server so no single import takes over ~5 ms. Exact picture, more draw calls.
- Give urgent messages that are not really urgent (status, deck_spans) the normal limit. Low effort.
- Traffic graph: fewer resets, or a smaller graph (~15-20 ms each, ~2.4 a minute).
- Compact binary for skins and trees instead of JSON. Decoding makes only 9-20 MB of garbage a minute, so this is **not**
  worth doing for frame spikes. It would help mainly on slow CPUs.

### F. Fixed-place spikes (15 lost ms/min here)
Shadows at t = 35 s and reflections at t = 131 s, in all three runs. Perhaps a first draw or a texture upload. Cause unknown.
Test: drive the place twice in one session. If the second pass is clean, it is a first-use cost and can be warmed up early.

### G. Server load boost
Existing switch: `--load-boost off`. If the boost is the cause, up to 0.8 ms a frame while it is on (a third of the time).
The price is later blocks. Test only; no code.

## 7. Experiment plan

Common rules: `game-ab.sh` on the test PC, at least 3 runs a side, alternating, warm first and then cold for whatever
wins. 06 + 07 on both sides. Read `hitches.*` causes and lost ms/min, frames over 33 ms, p99, engine phases,
`world.terrain_ready_s`, `world.road_tile_s`, seconds held. New mod switches are fields that default to today's
behaviour, set through `PRE_LUA`. New server switches are `BNGE_*` variables, off by default, set through `EXTRA_ENV`.

| step | what | switch | keep if |
|---|---|---|---|
| 1 | Record the reason for each rebuild (`roads.reloadLog()` exists, perfcap does not save it), the engine's own "Physics collision reloaded in ..." log line, and the patch state in the run's manifest | perfcap only | - |
| 2 | Idea A, patches on against off | test script; off with `BNGEARTH_TERFAST_OFF=1`, `BNGEARTH_TEXKEEP_OFF=1`, `BNGEARTH_DTSMOOTH_OFF=1` | becomes the new baseline |
| 3 | Re-check 06 on the new baseline | exists | still a gain |
| 4 | `reloadCollision` arguments: time each form, then drive into a new collider | probe | cheaper and still solid |
| 5 | B1, 0 / 20 / 30 s | exists | rebuild lost time down by a quarter or more |
| 6 | Count identical parts (B2), then build it | new `roads.KEEP_SAME_PARTS` | over 15 % identical |
| 7 | C1 | new `core` / `terrain` field, e.g. `REFRESH_HEAVY` | refresh spikes gone, no driving on ungraded road |
| 8 | C5, shadows off for the swap frame | new `terrain.SWAP_NO_SHADOW` | dark cannot see it |
| 9 | C2 as a yardstick for the best a smaller block can do | block size preset | decides whether C3 is worth it |
| 10 | G, boost off, and later the low-memory server settings | exists | frames better and blocks no later |

Steps 1-5 need almost no product code and decide most of the rest.

Ready on branch `perf/game-smooth` (2026-12-23, not run in the game yet), all off by default and switchable in the running game:

- `require('beamngEarth/rebuildlog').set(true)`: step 1's reasons, and step 6's count of unchanged resent parts. It
  hashes every arriving file, so its runs are not for timing.
- `require('beamngEarth/refreshhold').ON = true`: step 7 (C1). With about two refreshes a run, three runs a side will hardly
  show it in the totals: read `rebuilds.json`'s `refresh` counts (dropped, slot) and the swap frames themselves.
- `require('beamngEarth/roads').AHEAD_LEAD_S = 20` (or 30): step 5, no new code.
- `tools/perfcap/probe_reload.lua`: step 4. perfcap also records the patches' state, so a run says what it ran with.

MEASURED since, from the game's own log of three earlier test sessions (2026-12-22): the engine's physics part of a rebuild takes 15-16 ms
on average (max 32-50), 200 rebuilds, ~1,440 instances, ~6.2 MB. That is well under the 65 ms of the slow rebuild frames: most of such a
frame is elsewhere, so smaller collision meshes alone (D1) can win less than the frame suggests.

## 8. Visual pass for dark

Same place, same time of day, one switch at a time:

| where | look for | for |
|---|---|---|
| Chicago, State St through the Loop, 40 mph, several block moves | a jolt or a flicker at each move; the border between sharp and coarse ground ~500 m out | A, C |
| River bridges and lower-level streets in the Loop | wheels on the deck, no fall through, tunnel walls solid | B, D |
| Any dense block, driving at pavements and building walls after a fast approach | they are solid when reached | B |
| Turn round after 1 km and drive back | same, behind the car | B |
| Mountain road at a low sun (Stelvio or Yosemite) | hill shadows blinking for one frame | C5 |
| Street with kerbs, 2 m ground against 1 m | grass or earth through the road edge, softer slopes | C2 |
| Fresh area, first visit | road floating or sunk before the refresh arrives | C1 |
| Manhattan | everything above, with more buildings | all |

## 9. Doubts

- One city, one speed, one PC, noon, sun fixed. Counts per minute will differ elsewhere.
- That the patches were off is inferred from three signs, not from a log line of the runs. Their effect here is unmeasured.
- Why each rebuild happened is not recorded, so the split between driving, resends and trees in section 6B is a guess.
- Savings overlap: do not add them up. A, C2 and C5 all cut the same swap frame, and B and D the same rebuilds.
- Pavement collision triangles were not counted.
- Whether a smaller block also cuts the shadow part of a swap (23 ms) is unproven.
- The recorded engine probes are from 0.39-0.40 builds on other PCs. The runs are on 0.41.0.
