# What a warm session still redoes

24 December 2026. Follows [server-ram-05](server-ram-05-block-keys.md). Logs of the car drive's cold run and two warm runs on its cache
(one run each, server alone, 4 cores / 8 threads). In warm 2 the whole server used 592 core-s, the three road processes 304.

Labels: **measured** (from logs), **code-read**, **estimated**.

## In short

| | Finding | Done |
|---|---|---|
| Road tiles | Every road skin is built about 6 times while the weather's host is away | `BNGE_SKIN_KEY_SHOWN`, run once: see "Run on the server" |
| AI road graph | 48 core-s, of which 35 are bridge and tunnel solves. Keeping the graph is not safe | Not built, design below |
| Photo road verdicts | Made after the first plans, used from the next start by design | Design below |
| Gas station pads | The same pads, arriving in another order each session | Design below |

## 1. Road skins built again and again

**Measured**, warm 2:

- The skin builder logs one line per tile near a railway station: 212 builds of 37 different tiles. Cold: 99 of 29. Warm 1: 155 of 36.
- One tile's builds come 5, 7, 15, 28, 49 and 96 s apart: the retry wait of a tile built short of something, doubled each time.
- The weather's host refused requests in all three runs (38 failed road weather reads in warm 2).

**Code-read**, why:

1. A skin shows the tile's road state (dry, wet, snow), which needs the weather. Without it the state is unknown and the bare road is drawn.
2. A skin drawn with another state than the tile's own is neither looked up in the cache nor kept.
3. An unknown state also marks the tile short, so it is asked for again after 3, 6, 12, 24, 48, 96, then every 120 s.

So the bare road's skin is built from nothing each time, although it is the skin a dry tile keeps under its own key.

**The switch, `BNGE_SKIN_KEY_SHOWN=1`:** the skin is looked up under the key of the state it is drawn with. That key names every level the skin
reads, so snow never gets the bare road's skin. A skin drawn for want of weather is also kept. A passing step between two states is looked up but
not kept, as today. The tile still counts as short, so the real state is shown once the weather is there.

- Off by default; off, the old path runs.
- Tests: a second build is found, with the same bytes; the dry road finds it too; another level is never served it; off builds every time.

**What it can save, estimated:** the logs explain about 150 of the 304 core-s (nav graph 50, logged slow tiles 100). The repeats are the likely
bulk of the rest: 175 of them near stations alone, at a median of 0.4 CPU-s for the logged ones, is 70 core-s.

**How often players meet it is not known.** It needs the weather's host to refuse or be offline. Our PC runs many sessions a day, which makes a
refusal likelier than at a player's. With weather there, neither the fault nor the saving exists.

The project has an opt-in for the same retries, `BNGE_SHORT_CLIMB=1`: after three identical results a tile waits 120 s. It makes fewer retries;
this switch makes each one cheap. They can be used together.

**A side effect to know:** a skin found in the cache leaves its bridge chains unsolved in that process. The AI graph takes the road tiles' deck
heights where they are solved and its own otherwise, so its deck heights can differ. That already happens today in any warm session with weather.

**To settle the rest:** `BNGE_JOB_CPU=1` logs each road process's CPU by job kind every 10 s, with skins built and found.

## 2. The AI road graph

**Measured**, three builds a drive, CPU in the building thread:

| Run | Decks | Tunnels | Graph itself | Total |
|---|---|---|---|---|
| Cold | 31 | 19 | 11 | 61 |
| Warm 1 | 30 | 16 | 12 | 58 |
| Warm 2 | 22 | 14 | 13 | 48 |

**Keeping the finished graph is not sound (code-read):**

- Past 900 m from its centre, the ground is graded only under cells this process has planned already. The same centre gives other heights a
  minute later.
- Bridge chains are solved on the ground of whichever graph asked first, then reused. Chains the road tiles solved are preferred where there are any.
- So there is no single right output to keep, and "identical" can't be tested. A key would have to name all that history, and would hardly ever
  be met again.
- The centre is wherever the car was at that moment, so even a sound key would only hit when a drive repeats exactly.

**Updating only the changed part** has the same problem, and would save at most the 13 core-s of the graph itself.

**The part worth keeping is the solves.** Each process solves them again in every session, for the road tiles and the terrain as well.

- **Tunnels first.** Their ground comes from the place, not from the anchor, and their network is read the same way whichever cell asks.
  Keep one record per network, keyed by the contents of every cell read, the plans of the cells its ends are graded by, the elevation and
  water sources, the code and the switches. Store it only when no read failed.
- **Bridges** of the road tiles could follow. The graph's own bridge store can't, until its ground stops depending on what is planned.
- **The hard part:** a solve writes about a dozen tables (floors, sections, mouths, caps, approaches, pins). All must be saved and restored. The
  proof is a verify run as for the blocks: solve again and compare bit by bit.
- **Worth, estimated:** up to 14 core-s for the graph. The other processes' share is not measured.

## 3. Photo road verdicts

**Why they change (code-read, times measured):** untagged small roads are judged paved or unpaved from the aerial photo. That needs the photo's
tiles, which arrive after the road plans have started. In the cold run the four verdict cells were judged at 08:14:18-08:14:31, two minutes after the
teleport. By rule a run uses only verdicts made before it started, so that tiles, blocks and photos agree with each other. The next start uses them, and
every key that covers one of those cells, or a neighbour, changes.

It can happen again in later sessions: 689 of 767 candidates in the first cell were left unmeasured, and may be judged when more photo tiles are there.

**Two designs, to be done in this order:**

1. **Name only verdicts that change something.** Today the key holds all verdicts of the cell and its eight neighbours. A verdict that agrees with the
   regional guess changes no road, yet loses the plans and blocks. Instead, hash the resulting surface of the judged roads that differ from the guess.
   - Right only if everything a verdict feeds goes through the road's surface. The regional guess counts a window of roads, so its result must be
     compared per road, with and without verdicts.
   - Gain depends on how many verdicts differ. Not measured. In this cell 26 of 40 were "unpaved", so downtown Chicago may gain little.
2. **Settle at the end of the first session.** When the server is idle, or at the start of the next one before the car needs it, build the plans of the changed
   cells with the new verdicts. The CPU is not saved, only moved out of the drive.

**Not recommended:** using verdicts as soon as they are made (`BNE_ROADSURF_NOW=1` does this). A road could be gravel in one tile and asphalt in the next.
Making the plans wait for the photo would delay the first drive.

## 4. Gas station pads

**Measured:** no pad was new. The key's pad part switches between a few values, and the most common one, `366b232403`, is the empty set.

- Eight of the nine changes in the hold run's warm 2 go from "no pads" to some.
- In the other variant two blocks went back from pads to none. So it is order, not new data: a block takes the pads of the road tiles that
  happen to be finished before it.

It settles by itself once each block has been kept with each of its pad sets. **Design:** a road tile's pads are already in its cache entry. Before a block's key is made,
read the pads of the kept tiles round it. Then a warm session always has all of them. It costs a few cache reads per block.

## Not verified

- Neither new switch has run on the server. `batch-warmsession.sh` compares the skin switch on and off on one cache.
- That the repeats are the unexplained 150 core-s.
- That a real skin made without weather is byte for byte the dry road's. The builder reads the state only through the levels in the key
  (code-read); the tests use a stand-in mesh.
- Nothing looked at in game.

## Run on the server (2026-12-24)

MEASURED, one run each, same PC and drive, the weather's host refusing requests (34-38 times a run). Off was warm session 2, on was warm
session 3 of the same cache.

| | Off | On |
|---|---|---|
| Road skins built / found | 414 / 0 | 9 / 425 |
| Road tiles' CPU | 166 core-s | 46 core-s |
| Whole server | 515 core-s | 302 core-s |

Only the road tiles' ~120 core-s belong to the switch. The later session also found 14 blocks instead of 5, which accounts for part of the
rest. With weather there is nothing to save.
