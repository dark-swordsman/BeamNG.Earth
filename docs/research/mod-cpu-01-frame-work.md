# The in-game mod: work in each frame

Date: 2026-12-24. Branch `perf/mod-cpu`. Question: what can the mod's Lua do less of, with the same picture, on an ordinary drive?

**Nothing here was run in the game.** Labels: *measured* = earlier runs in the game, from the other notes; *isolated* = the mod's Lua run
outside the game with a stubbed engine, on a Ryzen 7 5700X3D that other jobs were also using; *code* = read, not measured.

## Short answer

1. The per-frame Lua is already lean. In the bench the whole of `core.onUpdate` takes 0.08-0.09 ms with an empty world, and
   `roads.update` 0.04 ms with 169 road tiles. The slow frames come from engine calls: block swaps, collision rebuilds, new objects.
2. So the useful work is fewer engine calls. Seven switches were built, all off by default. The largest makes about 20 % fewer tree and
   street-furniture items on a drive.
3. Two faults were found in the existing code:
   - A tile sent again with a row added or taken out in the middle draws wrong items: one missing, another doubled. `MATCH_RESEND` fixes it.
   - A tree or pole made solid 200 m ahead has no deadline and can wait 30 s for the next collision rebuild. A car at 17 m/s is there in 12 s
     and could drive through it. Today other rebuilds hide this. It matters more as we make rebuilds rarer. `LATE_POINTS` fixes it.

## What was built

All are fields of the module and can be changed in the running game. Tests: `mod/tests/test_trees_switches.lua` (108 checks),
`mod/tests/test_roads_switches.lua` (427). Each drives the same route with the switch off and on and compares the results.

| Switch | What it does | Isolated result |
|---|---|---|
| `trees.KEEP_SOLID` | solid items stay solid when their tile falls behind the car, instead of being removed and made again | items made -18 to -24 % over a 6.5 km route in three synthetic cities; rebuilds 14 -> 13, and 14 -> 14 in the densest |
| `trees.MATCH_RESEND` | a resent tile's items are matched by content; only changed ones are made or removed | an identical resend makes nothing and looks at no row; fixes the wrong items above |
| `trees.LATE_POINTS` | items made solid far ahead get a deadline | see the next section |
| `trees.LEAN_ITEMS` | no table or closure for each item made | choosing the shape: 356 -> 74-83 ns, 404 -> 0 bytes an item; same answer in over 100,000 cases |
| `trees.BAND_OWN` | a tile is looked at again only for distances that matter to what it holds | rows looked at -66 % (740k -> 250k); time saved lost in the noise |
| `roads.CAR_ONCE` | the collider check reads the car once, not twice for every tile and part | engine calls for the car 53 -> 1.4 a frame on average (they come in bursts of ~800, four times a second); Lua time of the check 0.0045 -> 0.0034 ms a frame |
| `roads.TRIM_DATA` | a road tile keeps of its message only what a move of the world frame needs | same rows handed on at first placing and at the move; memory saved not known for a city |

Costs and limits:
- `KEEP_SOLID` leaves more solid items in each rebuild: at most 342 more in the test, 600 allowed. Whether a rebuild gets dearer than the
  saved work needs the game. It saves steady work, not slow frames: the rebuild count hardly moves.
- `TRIM_DATA`: the rural tiles on this PC hold only ~3 KB each. All our modules' tables together were ~10 MB of 124 MB in an earlier
  measurement, so expect little.

## Items reached before they are solid

Isolated, with the real `trees.lua` and `roads.lua` rules on a 6.4 minute route at 17 m/s. The city is synthetic and its items are placed at
random, so far more of them stand near the car's line than on a real street. Counted: colliding items the car comes within 8 m of (96), and
how many of those no rebuild had made solid yet. Extra rebuilds stand in for those the game gets from roads and buildings.

| Other rebuilds | Not solid in time, now | With `LATE_POINTS` | Rebuilds, now -> with |
|---|---|---|---|
| none | 32 of 96 | 0 | 14 -> 25 |
| every 20 s | 12 | 0 | 20 -> 33 |
| every 12 s | 0 | 0 | 33 -> 37 |
| every 9 s | 0 | 0 | 43 -> 43 |

- Runs in the game had 6.4 to 8.7 rebuilds a minute (game-smooth-03), one every 7 to 9 s. At that rate the deadline adds none here.
- Somewhere between one every 12 s and one every 20 s the gap opens. So **turn `LATE_POINTS` on before anything that makes rebuilds much rarer.**
- Raising `roads.ROLL_DEFER_S` from 30 to 60 or 90 s cuts the bench's rebuilds from 14 to 7 or 5, but 61 or 76 of the 96 items are then
  late. **Do not do it alone.** With the deadline on as well it saves nothing: 25 rebuilds.
- Making items solid farther out (300, 400 or 550 m instead of 200) with the deadline on gave 24 rebuilds against 25: no real gain.
- Ignoring items beside or behind the car for the deadline changed nothing (25 -> 25). Not kept.

## Looked at and left alone

| Part | Isolated number | Why |
|---|---|---|
| Governor, marks and performance log | 0.08-0.09 ms a frame, 0.8 KB garbage | nothing left to win |
| Far road tiles and queue scans | 0.03 ms a frame; 0.11 with 1,562 parts waiting | too small |
| Minimap road index | 1.5 ms for a 4,800-link graph over 4 frames, worst frame 0.75 ms | does not explain the 54 ms frame seen once |
| Our part of a traffic graph update | 1.2 ms to build, 0.14 to copy, 0.22 to compare (880 links) | most of the 15-20 ms must be elsewhere, probably the game's own `map.reset` |
| Loading the mod's files | 35 ms for all 137, ~0.1 ms for a small one | not the 54 ms frame either |
| Street lights at night | 0.12 ms a pass for 6,760 lamps, 0.37 for 62,500, four passes a second | too small |
| Parking spots | 0.7-3.4 ms per 100 m with the game's own site code | already waits for a frame with room |
| JSON decoding | none | the game's decoder is native and fast (code) |
| Lua garbage | none | tree rows are already outside the Lua heap, and collection is already paced (code) |
| Sea, deck guard, plumes, overlays, weather and other timed modules | none | mostly on timers or only on change (code; not every line was read) |
| UI pages and apps | none | polls of 0.25-3 s (code; searched, not read in full) |

What explains the 54 ms minimap frame is still open.

## To measure in the game

One switch at a time, off / on / off / on, on the same warm city drive:

1. `KEEP_SOLID`: items made, mean and longest rebuild, sea+trees ms a frame, frames over 33 ms. Keep it only if rebuilds do not get longer.
2. `LATE_POINTS`: rebuilds a minute and their reason (`roads.reloadLog()`: more `urgent`?). Also look for trees or poles the car passes
   through with it off, best with `KEEP_SAME_SKIN` on.
3. `MATCH_RESEND`: trees and street furniture before and after tiles are sent again; `trees.resendsSame`, `resendsMatched`, `resendsGone`.
4. `CAR_ONCE`: `roads.steps.collideRange`, worst frame and mean, with a full city loaded.
5. `LEAN_ITEMS` and `BAND_OWN` together: sea+trees ms a frame and Lua garbage while loading.
6. `TRIM_DATA`: Lua heap after a long drive, and lamps, parking and sounds after a move of the world frame.

## Ideas that need the server

- **A digest for each part of a road tile or skin.** A rebuilt tile could then keep the meshes and colliders that did not change. Fewer objects
  made, and fewer rebuilds. `KEEP_SAME_SKIN` only helps when the whole skin is identical. This is the best idea left; turn `LATE_POINTS` on first.
- **Build a tile once.** One logged run had 113 tile builds for 82 tiles.

## Lines for the index

| Optimisation | Switch | Gain | State | More |
|---|---|---|---|---|
| Solid trees and furniture stay solid behind the car | `trees.KEEP_SOLID` | items made -18 to -24 % on a route | isolated | mod-cpu-01, on `perf/mod-cpu` |
| Resent tile: only changed trees and furniture made again; fixes missing and doubled items | `trees.MATCH_RESEND` | nothing made for an identical resend | isolated | mod-cpu-01 |
| Deadline for items made solid far ahead (a safety fix, needed when rebuilds get rarer) | `trees.LATE_POINTS` | none; may add rebuilds | isolated | mod-cpu-01 |
| No garbage when choosing each tree's shape | `trees.LEAN_ITEMS` | 404 -> 0 bytes, 356 -> ~80 ns an item | isolated | mod-cpu-01 |
| Tiles looked at again only for distances that matter to them | `trees.BAND_OWN` | rows looked at -66 %, time within noise | isolated | mod-cpu-01 |
| Collider check reads the car once | `roads.CAR_ONCE` | engine calls 53 -> 1.4 a frame | isolated | mod-cpu-01 |
| Road tiles keep only what is needed later | `roads.TRIM_DATA` | memory not measured | built | mod-cpu-01 |
| Longer wait between rebuilds while driving | `roads.ROLL_DEFER_S` = 60-90 | rebuilds halved in the bench, but the car reaches items that are not solid | worse | mod-cpu-01 |
