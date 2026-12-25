# Server CPU 05: ground planning and the rest of the chain solves

Follows [cpu-01](server-cpu-01-roads.md). Five switches, all **off by default**, all with the same output on and off in what was tested.
Nothing here has been driven in the game or measured in a whole server run.

## What it gave

MEASURED: jobs recorded in a real cold Chicago drive, four server processes replayed side by side (Ryzen 7 5700X3D, 4 of its cores,
other work running beside). "Off" is every earlier switch on and these five off, with the same kernel. Two runs each, mean of both.

| CPU seconds | Off (runs) | On (runs) | Change |
|---|---|---|---|
| Two road processes, 339 jobs | 316.9 (322.2, 311.5) | 286.5 (286.6, 286.4) | -10 % |
| of it: road tiles | 252.1 | 229.4 | -9 % |
| of it: 3 traffic graph builds | 18.6 | 14.9 | -20 % |
| of it: far tiles (68 jobs) | 6.8 | 5.4 | -21 % |
| Two block processes, 35 jobs | 129.0 (131.8, 126.2) | 122.9 (121.1, 124.7) | -5 % (the runs differ by 3 to 6 s, so roughly) |
| All four | 445.9 | 409.4 | **-8 %** |

Output: every answer and every file of all four processes the same, in both pairs of runs.

**Peak memory of a process: no clear change.** Road processes 1,680-1,751 MB off, 1,626-1,757 on; block processes 1,315-1,685 off,
1,324-1,589 on. The plan sets take 5.6 times less room (below), but their cache has a fixed limit and fills it with more sets.

## The changes

| Change | Switch | Gain alone (MEASURED) | Isolated test | Not covered |
|---|---|---|---|---|
| Merged plan sets held small, in Rust | `BNGE_LEAN_SETS` | one road process 158.6 -> 145.1 CPU-s; merges in three processes 805 -> 97 | test_lean_sets | see "Falls back" |
| Corrected bridge decks made by one process, read by the others | `BNGE_DECK_SHARE` | none seen in a road process; 99 of 119 makings taken from another process | test_deck_share | a real run with an elevation tile missing |
| The cells near points and the boxes round them found in one pass | `BNGE_POINT_CELLS` | none seen above the noise | test_point_cells | |
| A tunnel chain's ground road widths gathered once | `BNGE_HALVES_KEPT` | none seen above the noise | test_point_cells | |
| A footprint's samples measured once against the roads | `BNGE_QUICK_CLEAR` | the kernel 3.0 -> 0.88 CPU-s, all 398 calls the same | a Rust test (400 random cases, ties) | |

"Alone" for the first four is one run each of one road process (98 road tiles, 3 graphs), against 161.4 and 155.8 without. The second to
fourth came out at 157 to 158, which is inside that spread: they may each be worth 1 s there, or nothing. By the profile of a whole
drive the work they remove is about 15 (decks), 10 (points) and 4 (widths) of 1,034 CPU-s: ESTIMATE, and the runs above don't confirm it.
**`BNGE_LEAN_SETS` is the one that matters.** All need a rebuilt kernel except the decks and the widths.

### Plan sets held small

A tile's ground is graded against the plans of the cells round it, merged into one set. A set was four wide tables, about 190 bytes a
road piece, mostly rows that say nothing. At the 8 GB limit the cache (32-40 MB) was too small for what a drive goes back to, so the same
sets were merged again and again. `BngeLeanPack` keeps only what grading reads, about 34 bytes a piece: the same limit holds 5.6 times as
many (the recorded sets: 767 MB the old way, 137 MB this way).

Falls back to the old set when the experimental embankment or unbinned grading is on, and for callers that read the set's parts.
Compared: 97 merges and 38,315 grading calls in the recorded jobs, every one bit for bit the same.

### Corrected decks shared

A bridge deck in the elevation data is corrected before planning. The result depends on the map, the elevation and the planning frame
only, and up to four processes made it for the same cell. It's now a small file in the run's plans folder (18 cells, 0.8 MB in all). A
process waits up to 20 s for another one that is making it (3 s if it holds a claim itself), then makes its own. Results made
with an elevation tile missing are not kept.

## What the switches hold in memory

Counted object by object at the end of the four recorded runs (one run):

| Switch | Held per process |
|---|---|
| `BNGE_LEAN_SETS` | nothing extra: the sets live under the plan cache's existing limit (32-40 MB) |
| `BNGE_DECK_SHARE` | nothing extra: the planner's own deck table, up to its existing limit |
| `BNGE_POINT_CELLS`, `BNGE_QUICK_CLEAR` | nothing |
| `BNGE_HALVES_KEPT`, `BNGE_TUNNEL_LINES` | at most 2 packed chains at once, none left at the end |
| `BNGE_CHAIN_SHARE` | 2.5-3.4 MB of road hashes; the solved chains are files |
| `BNGE_TAG_ROWS`, `BNGE_DECK_GEOM` | under 2 MB each |

So none of these explains a peak that goes from 6.8 to 7.3 GB. Either it's the spread between single runs or something else grew.

The largest tables kept beside the map layers belong to older code: bus station items 33-44 MB in **every** process and road
ends 13-20 MB. In the road processes also speed limits 24-25 MB, sign rows 16-18 MB and parsed land cover tags 16 MB.

## Answers to the questions

**Planned or solved more than once?**
- Merged plan sets: yes, about 8 times each. Fixed.
- Corrected decks: yes, between processes. Fixed.
- Bridge and tunnel chains between processes: `BNGE_CHAIN_SHARE` covers it. Inside a process the same chain is solved again only
  for another store: the traffic graph's bridges (2.9 of 3.2 s in one process gave what the tiles' store had) and the tunnels once
  for planning and once for tiles (about 2.4 s in one process). Both always gave the same result. Not fixed, see the ideas.
- Road stages: made once a process and shared on disk already.
- `enu_to_geodetic`: the large grids are the deck corrections' points. They repeat between processes, not within one.

**Computed and never used?** Most of a merged set's columns, and the second measuring of each footprint sample. Nothing else found.

**The rest of the tunnel solve as one Rust kernel?** Not done. Its time is in chains of ten parts and more (about 1.4 s for a bridge, 2.3 s
for a tunnel with its planning), spread over many steps that go back to the planner for ground. No single loop is worth a kernel.

**Far tiles (`_far_geo_build`, 41.5 CPU-s in the drive's profile):** bridge chains on raw ground 16.6, buildings 14.7, of which 6.8 cutting
footprints clear of roads (now 3.4 times quicker in the kernel).

## New Rust kernels (native/earthfast/src/leanpack.rs, pointcells.rs, bldclear.rs)

The shipped binary does not have them. Without them the switches change nothing.

- class `BngeLeanPack`, with `grade` and `near`
- `plan_merge` has a new last argument, `lean=False`: the one signature that changed
- `bnge_near_cells`, `bnge_one_tile`, `bnge_boxes_near`
- `set_fast_kernels` knows one more bit, 256 (`BNGE_QUICK_CLEAR`)

## Next ideas (gains are ESTIMATES for a 300 s cold drive of about 1,034 CPU-s)

1. **Bus station items kept only where a station is near.** 33-44 MB in every process, so perhaps 150-250 MB of the 8 GB. Memory only.
2. **The traffic graph takes the tiles' bridge chains** when every ground height it reads agrees: 5-9 CPU-s. The check is the hard part.
3. **Far bridges shared between processes** like the near ones: up to some of 16.6 CPU-s. How many repeat is not known, as the recorded jobs
   have none.
4. **Chains of one part not shared:** a one-part tunnel solves in 3.4 ms, about what sharing it costs: 3-5 CPU-s.
5. **Tunnels solved for planning reused for tiles:** about 2 s a process where the results agree.

Looked at and left: skipping far roads by box in the tunnel cover test (3 CPU-s). Nearly parallel lines can "cross" there by rounding alone,
so a skip can't be shown to give the same answer.

## Tests

- 48 test modules that touch these files, after merging the main process work: 48 OK with every switch off, 48 OK with every switch on
  (`tools/run_tests.py --par 4`, locally built kernel).
- Tests that read the parts of the old plan set (test_plan_sets_bound, two in test_revisit_scopes) are pinned to `BNGE_LEAN_SETS` off.
- Rust: 707 of 709 pass. Two `jobtrace` tests fail here; that file is not changed by this work, and the cause was not looked into.
- Not tested: a whole server run, the game, Windows, another city.
