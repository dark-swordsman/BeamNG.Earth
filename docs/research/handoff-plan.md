# Plan for handing the results over

For the last step of the performance work, once testing and the visual check are done. No pull request: one issue with what we found, so
the maintainers can pick what they want to build.

## 0. Before anything is published: dark's own review

Order of the last steps: visual check, then this review, then the issue and the folder. Nothing goes out that dark has not read,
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
