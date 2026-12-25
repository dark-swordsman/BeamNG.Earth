# Server CPU 01: roads

Work on the road side of the server: road tiles, the plans of the ground under roads, the traffic graph and the signs. Every
change has its own switch, is **off by default**, and gives the same bytes on and off on what was tested. Nothing here has been
driven in the game or measured in a whole server run.

## What it gave

All numbers are CPU seconds on a desktop (Ryzen 7 5700X3D, 4 cores of it, other work running beside). Downtown Chicago.

| MEASURED (1 run each) | Off | On | Same output |
|---|---|---|---|
| 82 jobs along State Street, an empty cache | 233 | 116 | 754 of 754 files |
| of it: traffic graph / road tiles / signs | 95 / 101 / 37 | 50 / 49 / 17 | |
| Jobs recorded in a real drive, two road processes (339 jobs, 218 of them road tiles) | 362 | 227 | every answer, 2,909 of 2,909 files |
| of it: road tiles / signs / 3 traffic graph builds | 270 / 44 / 33 | 169 / 28 / 16 | |
| The same drive's block process (29 jobs: terrain, 8 ground plans, photos) | 95-108 | 69 | every answer but the clock times, 294 of 294 files |

The recorded jobs ran one process after another, so each found what the one before had kept; in a real run several work at once. The
block process's "off" was measured twice, with other work beside it once.

An estimate for a whole cold drive isn't given: the last whole-server profile had none of these switches on.

## The changes

"Isolated test" is the unit test, and what it compares. "Not covered" goes for all of them as well: the game, Windows, a whole
server run, cities other than Chicago with real data.

| Change | Switch | Isolated test (inputs) | Same bytes | Gain alone | Not covered |
|---|---|---|---|---|---|
| A road tile lays out only the stations in its reach | `BNGE_STATION_REACH` | test_stationreach (made-up groups, distances at the limit) and 50 real tiles | yes | 14.7 -> 4.4 CPU-s for 50 tiles | cities with many large stations near each other |
| Exit signs: far decks and other tiles' signs skipped by boxes | `BNGE_SIGN_BOXES` | test_sign_boxes, 28 real tiles | yes | 17.7 -> 5.7 CPU-s for 28 tiles | |
| A tunnel chain's ground roads packed once, asked by box | `BNGE_TUNNEL_LINES` | test_groundlines (random lines, points on the limit) | yes | only in the set | |
| Bridge parts paired by boxes, tagged outlines kept | `BNGE_DECK_GEOM` | test_deckgeom (random decks, touching boxes) | yes | only in the set | |
| Small chain and plan loops in Rust (list below) | `BNGE_NATIVE_MATHS` | test_nativemaths (random lines, ties, repeated points, missing heights, -0) | yes | 1.5 to 58 times a call; ramps beside a deck 6.5 times | needs a rebuilt kernel, without it nothing changes |
| Fence, barrier, shelter and road rows found once a map layer | `BNGE_TAG_ROWS` | test_tagrows | yes | only in the set | |
| Tile props from the map features near it | `BNGE_PROPS_NEAR` | test_tagrows, the props' own tests with it on | yes | only in the set | |
| No ramp layouts for tiles no highway reaches | `BNGE_RAMPS_NEAR` | test_ramp_merges | yes | only in the set | |
| Traffic signal spots: the ground asked once, decks without paint | `BNGE_SIGNAL_SPOTS` | test_signal_spots | yes | only in the set | |
| Signs: state line edges cut to the cell once | `BNGE_BOARD_EDGES` | test_board_edges | yes | only in the set | other countries' borders |
| Bridge lifts made once for both ends | `BNGE_END_PAIRS` | test_end_pairs, one real graph | yes | 1,229 -> 628 makings, 3.9 -> 2.5 s in one graph build | |
| Height limits asked by box | `BNGE_LIMIT_BOXES` | test_end_pairs and the grading tests with it on | yes | only in the set | |
| A bridge or tunnel chain solved by one process, read by the others | `BNGE_CHAIN_SHARE` | test_chain_share (below) | yes: 670 real solves in 4 processes compared, none differs | 304 -> 296 CPU-s for the recorded jobs of 3 processes with the other switches on | processes solving at the same moment, real tunnels under water, hills |

`BNGE_CHAIN_SHARE=check` solves as always, compares with what another process kept and logs a difference: use it first in another
city.

## Chains solved by several processes

In the whole-server profile (all merged switches on, none of these) chain solves were 240 of 1,195 CPU-s, spread over two block and
two road processes. In the recorded jobs, 670 solves were for 319 different chains.

- **What is shared:** whole chains read complete, with the parts, piers, trusses and tunnel sections that go with them. They
  live in the run's own plans folder and go with it.
- **What the key holds:** region, the ground's kind and zoom, the map data's versions, and the content of every line, spec and limit
  the solve starts from, in order. Tested: a wider road, a moved end, another ground, map release or run is solved again. The
  first version of the key cost as much as it saved (each chain hashed thousands of ground roads again); each road is hashed once now.
- **Not kept:** solves with a fault or a missing lidar tile, parts of chains, the traffic graph's own chains (their ground depends on
  what the process planned before).
- **Waiting:** a process waits up to 20 s for one that is solving the chain, 3 s if it holds a claim itself, then solves it. A
  damaged file is solved again.
- **What it can save:** in those jobs 11.7 of 45.7 CPU-s of solving were for a chain already solved under the same content (a little
  of it is plans against tiles, which are kept apart). The rest are first solves, or the same chain with other surroundings loaded,
  which may differ. More processes at once should share more: not measured.

## New Rust kernels (native/earthfast/src/chainmaths.rs)

The shipped binary does not have them; `python tools/build_native.py` makes one that does. No signature that exists was changed.
With `BNGE_NATIVE_MATHS` on, `grade_points_binned` and the railway station centre also take a quicker way inside.

- `bnge_curve_try(s, want, cap: f64[n], z0, zl, g0, gl, step, l, k: f64, iters: usize, limits: (f64, f64, f64)) -> f64[n] | None`
- `bnge_seg_dist(p: f64[N,2], a: f64[M,2], b: f64[M,2]) -> f64[N,M]`
- `bnge_point_line(x, y: f64, line: f64[k,>=2], eps: f64) -> f64`
- `bnge_crossings(parts: [f64[k,>=2]], ground: [f64[k,>=2]]) -> [(part, ground, arc, x, y)]`
- `bnge_over_tunnels(mask: bool[n] in place, e: f64[n], n: f64[n], lines: [(f64[k,2], half width)], keep_in: f64)`
- `bnge_deck_beside(lines: [f64[k,>=2]], widths: f64[n], step: f64, touch: f64) -> i64[p,2]`
- `bnge_arc(line: f64[k,>=2], hyp: bool) -> f64[k]`
- `bnge_simplify(pts: f64[n>=3,>=2], tol: f64, ztol: f64 | None) -> bool[n]`
- `bnge_rdp(p: f64[n,2], tol: f64) -> i64[k]`
- `bnge_nearest_seg(x, y: f64, line: f64[k>=2,>=2]) -> (segment, distance, t, x, y)`
- `bnge_interp_rows(at: f64[m], xp: f64[k], pts: f64[k,>=cols], cols: usize) -> f64[m,cols]`
- `bnge_centroid(xy: f64[n,2]) -> (x, y) | None`
- `bnge_path_len(line: f64[k,>=2]) -> f64`
- `bnge_line_boxes(lines: [f64[k>=1,>=2]]) -> f64[n,4]`
- `bnge_ends_joined(ends: f64[n,4], skip: [bool], near: f64) -> [bool]`
- `bnge_clip_half(poly: f64[k,2], v: f64[k]) -> f64[m,2]`

## Looked at, nothing done

- **The traffic graph built 13 times:** with the switches on, the builds after the first cost mostly the chain solves of the new
  strip and about 1.4 s for the graph itself. Keeping each road's part of the graph is possible (idea 2).
- **Tunnel ends planned that nothing uses:** the solve already asks the graded ground only at portals.
- **Station items:** 4 % of a road tile is still reading them, in Rust already.
- **Road tiles:** the profile is flat now, the largest single function is 5 % (grading points, Rust already).

## Next ideas (gains are estimates)

1. **One canonical set of surroundings for a tunnel or bridge chain**, so that the same chain always gives the same key: up to about
   4 of 45.7 CPU-s of solving, and a store would no longer depend on which cells were read first.
2. **Keep each road's part of the traffic graph** between builds: about 1 s of each later build.
3. **The traffic graph's chains from the road tiles' store**: it solves again what the tiles solve. Their ground differs (the graph
   takes only cells already planned), so this changes output and needs a decision first.
4. **The rest of the tunnel solve as one Rust kernel**: what is left is many small numpy steps.

One thing seen on the way: the store of the bridges takes the ground of whoever asks first in a process. If the traffic graph asks
first, it is the graph's. That was so before; such a store is never shared.

## Tests

43 test modules that touch these files, every switch on and every switch off, after merging the terrain work: 43 OK, 0 not OK,
both ways (`tools/run_tests.py --par 4`, a locally built kernel).
