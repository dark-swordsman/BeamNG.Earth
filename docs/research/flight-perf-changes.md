# Flight performance: changes tried, in order

The master list of every change tried in the flight performance work, newest last. Each line links to its own
write-up (`flight-perf-NN-short-name.md` beside it): what was changed and why, the runs before and after, and the result.
What actually helped is marked **helped**; changes that did nothing or made things worse stay listed too, so they
are not tried again.

Background, the system map and the baseline runs: [flight-perf-2026-12-19.md](flight-perf-2026-12-19.md).

## How a change is judged

- Every change is measured with `tools/perfcap/perfcap.py` (the same capture each time) on the same route, cache
  state and machine as its baseline, at least 3 runs each side. The comparison table goes into the change's write-up
  (`perfcap.py compare <baseline runs> <change runs>`).
- Test machine unless stated: the living room PC (i7-7700K, 31 GB, RTX 2080 Super at 130 W, BeamNG.drive 0.41.0),
  dev from source. Cold = a fresh copy of the `base` cache; warm = the same cache after one run.
- Result words: **helped** (better than run-to-run noise on the numbers it targets, nothing else worse), **mixed**
  (better on some, worse on others: say which), **no effect**, **worse**, **reverted**.
- Upstream: no PRs. The end product is one write-up for upstream, posted as an issue: this list and the write-ups
  behind it, with what helped first. Fork changes are experiments that prove an idea; upstream implements what they
  choose.

## Changes

| # | Date | Change | Targets | Result | Branch / commit | Write-up |
|---|---|---|---|---|---|---|
| | | (none yet: baselines first) | | | | |

## Baselines

| Name | Date | Route / profile | Cache | Commit | Runs |
|---|---|---|---|---|---|
| chi-low50 game | 2026-12-19 | Chicago O'Hare -> Loop, 150 m, 50 m/s (`profiles/chicago_low50.json`), with the game | cold (base copy) | 5377f6054, 6c9296931 | chi-low50-c1, chi-low50-r1 |
| chi-low50 replay | 2026-12-19 | the recording of chi-low50-r1 played to the server alone | cold (base copy) | 95a450ec4 | chi-replay1..3 (server PSS / CPU spread 1-3 %) |

## Write-up template (`flight-perf-NN-short-name.md`)

```markdown
# NN: <change in a few words> (<date>)

## What and why
<the problem it targets, with the baseline numbers that show it; the code changed (files, the idea)>

## Runs
<machine, route / profile, cache state, commits; the perfcap compare table, baseline vs change>

## Result
<helped / mixed / no effect / worse, by how much on which numbers; what it costs (memory, detail lost, risk)>

## For upstream
<general or flight-only; what upstream would need to do to adopt it (the idea, where in their code, risks)>
```
