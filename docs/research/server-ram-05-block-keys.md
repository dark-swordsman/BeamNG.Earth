# Server RAM 05: finding kept terrain blocks after a restart

2026-12-23. Follows finding 4 of [report 03](server-ram-03-repeated-work.md). Code is on the branch `perf/repeat-work`, every part off by
default. The first runs (2026-12-24) and the three fixes they led to are in the second half, from "First runs".

## The switches

| Switch | What it does | In the block key? |
|---|---|---|
| `BNGE_BLOCK_KEY_STABLE=1` | Blocks kept in one run can be found in the next | yes, so on and off never share a block |
| `BNGE_KEY_WHY=1` | Log line per block and per cell's plans: found, or which key part changed | no |
| `BNGE_NAV_STATS=1` | Log lines per AI road graph build: what asked for it, CPU by step, size | no |
| `BNGE_BLOCK_VERIFY=1` | Kept blocks are built again anyway and compared bit by bit | no |

## The two values that were new at every start

**The process number (`BNGE_GPU_OWNER`)** is left out of the key. It decides which process may use the GPU. The GPU code only makes
compressed textures and finds seams in photos. The block cache holds heights, material numbers and tunnel holes, so GPU or CPU makes no
difference to it. A test fails if a new kind of GPU work appears.

**The session folder (`BNGE_PAGES_SESSION`)** is replaced by what is in it: each dataset's name and a hash of its chosen manifest.

- `MapData.versions()`, already in the key, names only some of them: rails, lanes, OSM tags, stations, and German decks; drive, road areas and
  the bridge inventory when switched on.
- **Not in the key before, except through the folder name:** signs, US level crossings, regional data, building years, building colours, tall
  buildings. So dropping the folder name would have been wrong. They are now keyed by their build. Some of them are probably never read by a
  block, but keying them costs nothing: they are chosen before the workers start.
- **Left out on purpose:** snow, leaf type, water share, power plants, building roofs, New York's buildings and tanks. No block reads them, by code
  reading. Some are chosen minutes into a run (about 4 minutes in one kept cache), which would give a run's first blocks a different key
  each time. The bridge inventory is left out here because `versions()` has it whenever a rule reads it. A test lists who may read these and
  fails on a new reader.
- **A dataset nobody listed is keyed.** If one is first chosen while a block is being built, that block is not kept. So a kept block's key names every
  build it can have read.
- If the folder can't be read, or regional data comes from a local folder, the old path is used, as before.

The "last block at this place" note leaves these builds out, as it already does the map data's versions.

## Other values that can differ between starts

| Value | Differs when | Left as it is because |
|---|---|---|
| `BNE_MT_ENDPOINT` | Every start without an elevation archive | On purpose: those heights have no known version. Everything misses, not only blocks |
| `BNGE_LIDARZ`, `BNGE_DECISIONS`, `BNGE_DEM_CDN`, `BNGE_AERIAL_REQUEST_URL` and similar | The project's online switch file changes or can't be read | They can change what is built |
| `BNGE_NATIVE_THREADS`, `BNGE_USER_DIR`, `BNGE_NET_SHARED` | Core setting, game folder or cache folder changes | Same on a normal restart. Copying a cache to another folder misses |
| Photo road verdicts | After the first visit | They change the ground. Finding 5 of report 03 |
| Pads of fuel and bus stations | Which road tiles were built before the block | They change the ground and its paint. **May still cost hits**; `BNGE_KEY_WHY` shows it |
| Map data versions not known yet at the first block | A first run | The block is not kept |

Rough blocks are never kept. Blocks built while lidar is missing are not kept either, so neither reaches the key.

# First runs, 2026-12-24

One run each on the LAN PC: the cold car drive through Chicago, then warm runs on the same cache.

| Run | Server CPU, switch off | on | First graded block, off | on |
|---|---|---|---|---|
| Cold | 1,223 core-s | 1,210 | 118 s | 117 s |
| Warm 1 | 1,187 | 1,158 | 112 s | 111 s |
| Warm 2 | 669 | 645 | 33 s | 7 s |

`BNGE_BLOCK_KEY_STABLE` alone was not enough. Three causes, three more switches, all off by default:

| Switch | What it does | In the block key? |
|---|---|---|
| `BNGE_CHUNK_CELLS=1` | A terrain chunk is the same whichever block builds it | yes |
| `BNGE_BLOCK_PADS_PAINTED=1` | A block is keyed only by the pads that can paint it | yes |
| `BNGE_PIN_HOLD_DAYS=30` | A weekly data build stays in use for 30 days instead of 1 | no: the build used is already in every key |

## 1. One kept block was not what a fresh build gave

**Not a missing key input and not random: a chunk's heights depended on which block asked for it.** The original server has this too, with every
switch off, because its chunk memory shares chunks between blocks in the same way.

- Measured, verify run: chunks (-3..-1, 4) were built twice in that one run. As part of block 128,128 they matched the kept ones. As
  part of block 128,384 they did not.
- Block 128,128 was missing chunks near one map cell only. Block 128,384's missing chunks also reached the next cell east, so its grading
  call used the road plans of both cells.
- The plan merge counts road pieces that run straight into each other as one road. In the east cell, Ida B. Wells Drive's two carriageways join.
  With that cell in the call they count as one road and blend differently, 250-650 m away.
- Reproduced from the run's own saved plans, with the two blocks' exact chunks: 0.0049, 0.0412 and 0.0529 m, the same three numbers as the
  verify log. With `BNGE_CHUNK_CELLS`: 0 in all six shared chunks.

The fix grades each chunk by its own map cells, grouping chunks that share them. In that test it took the same time (0.25 s against 0.22 s).

**Side effect:** where a road like this crosses from one set of cells to the next, a small step (up to about 5 cm here) stays at the chunk's
edge. Today it is there too, at the edge of whichever block came first. The real cure is in the plan merge: a rule for "same road" that does
not depend on how many cells were asked for. Not attempted.

**Use `BNGE_BLOCK_KEY_STABLE` only together with `BNGE_CHUNK_CELLS`.**

## 2. Nine of twelve blocks missed only because of pads

- The key held every fuel, bus and shop-front pad within 250 m, in the order the road tiles handed them over. That order and set follow timing.
- By code reading, neither matters to the block. Each of the three painters fills one material over all its shapes. A pad beside the block
  paints nothing in it. Bus yards also level the ground, but that is in the chunk keys already.
- The new key holds only the shapes that reach the block (8 m margin), sorted. Tests compare the painted result with the key: same paint in
  another order gives the same key; a moved, missing or different pad does not.
- Still a miss, rightly: a block first built before a pad inside it was known.
- The gain is small. Measured, warm 2: these blocks already read all their heights from disk, so a miss costs the paint, about 1-3 s of work
  each, more when they waited for something else.

## 3. Warm 1 found nothing

**The data builds did not finish late. The test's cache was five days old.** Measured from file times:

- The base cache was saved on 19 December with the weekly builds of 11 December. A run always uses the builds on disk.
- Anything older than a day is fetched again for the *next* start. The cold run did that within a second of starting, and got the builds of
  22 December. So warm 1 ran on other data than the cold run.
- For a player this happens about once per weekly build, not at every second session.

**The new build changed almost nothing.** Both builds are in the test cache, so their tags could be compared, 420 map cells round Chicago:

| | Cells |
|---|---|
| Same content | 416 |
| ... of those, all the cells round the route | 50 of 50 |
| Same content, rows in another order | 407 |
| A road's tags really changed | 4 (7 roads) |

**A key on the content of the cells used would be right in 99 % of cells, but is not safe yet**, for two reasons:

- The tag join keeps the first of two equal same-name roads, so row order can change the result. It would have to be sorted first, which is an
  output change.
- A cell's plans read other cells: neighbours, and the whole length of a tunnel or bridge chain. No list of cells read is kept, and a fixed
  radius would miss a long tunnel. A wrong hit is worse than a miss.

**So the switch holds the build instead.** Nothing is ever served under a wrong key, because a run reads the build its keys name. Costs:

- Map tags are up to 30 days older.
- A place not visited yet needs the old build's files from the data host. Measured: the build of 11 December was still served on 24
  December. How long the host keeps builds is not known.

**What it can't fix:** the photo road verdicts. In warm 1 they had changed for all 11 blocks that had been kept before, and for 15 of the 25
plans. Those miss in any second session at a new place. Holding the build can bring back about 10 of 28 plans in warm 1, and no blocks.

No output is served as if it had tags when it had none: a failed first fetch marks the build incomplete, and "none" is a build name of its own
in the key. The switch changes neither.

## Not verified

- The three new switches have run in unit tests and the replay of saved plans only. `batch-blockkey2.sh` runs them on the server.
- Chunk differences from causes other than the grading's cells. The verify run is the check, on one route.
- Nothing looked at in game.
- That blocks hold nothing unkeyed beyond these datasets. `BNGE_BLOCK_VERIFY` tests this for one route.
