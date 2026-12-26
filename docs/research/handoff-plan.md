# Plan for handing the results over

For the last step of the performance work, once testing and the visual check are done. No pull request: one issue with what we found, so
the maintainers can pick what they want to build.

## 0a. The visual check, by video

Not by hand in the game: the same drives recorded twice at 1080p60, and watched side by side.

- **Old** = upstream's code at the base commit, their own kernel, no switches. **New** = our code, everything on.
- **I-25 south of the 470 interchange near Denver, at 75 mph** (`tools/perfcap/profiles/denver_i25.json`): town to open hills in one drive.
- Several other areas (Chicago, New York, Los Angeles, Phoenix; abroad London, Innsbruck in the Alps, Tokyo), from the same starting cache, with the same time of day,
  fixed clear weather and no traffic, so that what differs is ours.
- Stacked top (old) and bottom (new), each with its frame time graph. Matched by place on the route, because the mod holds the car while ground
  loads and the two fall out of step; how far apart they are in time is shown on the picture.
- Under each half, live graphs on the same scales: memory and CPU of the Earth server and of the game apart, and how busy the graphics card is.
  Sampled once a second; the recorder's own CPU use is not in them.
- Also standing views with everything loaded, compared picture by picture: these show missing or changed things apart from loading.
- Recording costs the game something. Performance numbers come from runs without recording.

## 0. Before anything is published: dark's own review

Order of the last steps: visual check, then this review, then the fresh pass (0b), then the issue and the folder. Nothing goes out that dark has not read,
understood and tried. To make that doable:

- **Trim first.** A switch with no measured gain, or too little for its code, is dropped from the hand-off (it stays in the branch's history).
- **Review in groups, biggest gain first**, e.g. memory limits, shared data, repeated work, roads, ground, the mod. One sitting a group.
- **One page per change**, the same page the folder in part 2 uses, so the review and the report are one job. Each page has:
  - what it does in plain words, and why the original was slow or big;
  - the code to read: links to the few places that matter, and how many lines;
  - what could go wrong, and whether the output stays identical;
  - how to try it: the switch, a small command that shows it off and on, what to look at in the game, and the expected numbers;
  - what tests cover it, and what nobody has checked.
- **A checklist** with three boxes a change: understood, tried, keep or drop. dark ticks them; an unticked change is not in the report.
- Anything dark can't follow from its page gets a simpler page or simpler code, or is dropped.

## 0b. After the review: a fresh look at the code as it is now

dark, 2026-12-25: before the write-up, start the search for optimisations again from the code in its current state, not from the old list.

1. **Map what is there now.** For each large piece of data: its form, its size, who makes it, who reads it, how often it is made again, what it costs to make.
   Measured on the new code, with everything on.
2. **Compare with every change we made.** Which ones now overlap, could be one mechanism, or work around something a later change removed?
3. **Look for more:** tables that can be combined, other formats and structures, other algorithms, more work moved into Rust.
4. **Spend the room we made.** The data is smaller, so the same memory holds more of it. Find where keeping more saves work:
   - the share of requests each cache answers, and what a miss costs in CPU time, at several cache sizes;
   - which results are thrown away and made again within a drive, and between two starts of the server;
   - larger finished results worth keeping (whole worked-out cells, not their parts);
   - compression for data that is kept but rarely read (memory and disk), measured as MB saved against ms to unpack.
5. **Judge by** CPU, time until the world is ready and frame spikes for a car player, at a fixed memory limit. Try each idea on recorded jobs first.

Known starting points: map cells and plans made again after a small cache drops them (plans are held to 24 MB now), the same tables worked out once in each
process, and fewer processes with more threads.

Found by the recordings of 2026-12-26 ([both rounds](recordings-2026-12-26.md)):

- **Tokyo never finishes loading in our version** at the 8 GB limit: the distant land stays mostly missing for minutes and the road tiles come late. Seen in both rounds.
- **A few distant bridge tiles fail and are asked for again, 100 to 230 times** (`brfar`, `ValueError`). The original does it too, at three of the same four tiles.
- The load boost ends after 2 minutes although Tokyo is still loading; rail data is worked out twice there.

## What was already there, and what is ours

The report keeps these apart, on every page and in the issue. Checked 2026-12-24 against `8c09ea1d6`:

| | Examples |
|---|---|
| **Already in the project; we only measured it** | Quality presets Low to Extreme; ground grid 1 or 2 m (`groundGrid`, `BNGE_GROUND_SQUARE`); ground photo size; terrain detail; building and tree distance; the memory limit setting (`maxRamGb`, `--max-ram-gb`); core limits; `BNE_DEM_ZOOM` |
| **Already there, changed by us** | The memory limit: it did not hold (13.4 GB with 8 GB set); our switches make it hold much closer |
| **New, ours** | All 68 switches in the everything-on setup, the mod's nine switches (`ONE_REBIND`, `NEAR_ONLY`, ...), `BNE_RAILWAYS=off` with its menu entry, the measuring tools |

A gain from an existing setting is advice to players or a different default, never presented as our optimisation. Check the list again on the
final base commit: `git grep -w NAME <base commit>` finds nothing for a name that is ours.

## 1. The issue

Short and clear, readable without opening anything else:
- what we measured, on which PC, and the before and after totals (RAM, CPU, time until the world is ready);
- the best changes first, one line each: what it does, what it gains, what it costs or risks;
- bugs found on the way (e.g. `railunderpass.holes` swallows `Abandoned`, so a block goes on without its hole);
- what was not tested;
- a link to the folder below.

## 2. A folder in this repo

- `README.md`: basic. The summary, how to read the rest, how to turn the switches on.
- One page per improvement (or group that belongs together): the problem, what we changed, the numbers, the switch, links to the code.
  Sources: [optimizations-index.md](optimizations-index.md), [flight-perf-changes.md](flight-perf-changes.md) and their write-ups.
- Link code by commit, not by branch, so the links keep working.

## 3. The full diff against where we started

- Work started 2026-12-19 on upstream's `dev` at `7c283f56b`. We have merged newer upstream versions since, so a plain diff against that commit
  also shows upstream's own changes.
- **Only our changes:** `git fetch upstream`, then `git diff upstream/dev...HEAD` (three dots: against the last upstream commit we merged,
  `8c09ea1d6` on 2026-12-24). Write the final base commit into the README, and use it for a compare link in the fork.
- Leave out the notes to see the code alone: add `-- . ':!docs'`.
