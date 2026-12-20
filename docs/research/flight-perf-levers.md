# Flight performance: tools and levers

What we can use to find out what costs CPU and RAM, from the cheapest test to the most complete. Each lever says what
it isolates and whether we have **tried** it here yet. Changes and their results go in [flight-perf-changes.md](flight-perf-changes.md).

## Measurement

| Tool | What it measures | Status |
|---|---|---|
| `tools/perfcap/perfcap.py record / summary / compare` | One run folder: game frames (100 ms bins, every frame, spikes with engine phases and mod parts), per-pool CPU / RSS every 200 ms, PSS / swap every 1 s, the run's server log, world loading times (session_report) | **tried** (idle, Chicago cold and warm) |
| `tools/session_report.py --log <run>/server.log` | Load times: terrain blocks (queue / work), road tiles, plans waited for, late tiles, stack dumps | **tried** (inside perfcap) |
| `BNGE_JOBTRACE=<dir>` + `tools/jobtrace_report.py` | Every pool job: dispatch -> start -> finish, per slot and process: where queue time goes | not yet |
| `perfcap.py replay --drain --seconds CUT` | Fixed work: frames stop at the cut, the connection stays until the server is idle. Core-seconds and drain time compare between levers (a fixed-length run cannot: the server is CPU bound) | **tried** (90 s cut: 177 s drain, 715 core-s) |
| py-spy `--native` (`profile_run.sh RUN REC --native`) | Rust vs numpy vs Python per pool (earthfast stripped: no Rust names) | **tried** |
| `tools/profile_build.py --at LAT,LON --tiles N` | One road tile / far-building tile / terrain block in one process under cProfile, cached map data, no downloads: which functions cost the time | not yet |
| The mod's profiler (`docs/RUNTIME_PROFILER.md`) | Engine phases, Earth's Lua scopes, server worker timeline in game. Its window costs ~30 ms a frame: collapse it | used in BeamNG.Flight only |
| memwatch log lines (`earthd.memwatch: memory: ...`) | The server's own memory split per pool, sheds and replacements | seen in run logs |

## Isolation: test one part at a time

| Method | Isolates | Cost | Status |
|---|---|---|---|
| **Server replay** (`BNGE_HOST=on BNGE_HOST_RECORD=DIR` on one real flight, then `tools/hostreplay.py REC PORT OUT` against a headless server) | The whole server (pools, memory, CPU, how late the world is) with the game's exact requests and no game. `--fast`: throughput | ~10 min at real time | **tried**: matches real runs on server PSS / CPU (replay1); open loop, so a few requests go stale (abandoned): loading times with care. Recording needs `BNGE_HOST=on`; the replayed server runs the normal connection. `perfcap.py replay`, `earth-perf.sh serve` |
| **Builds-cold cache** (a cache after one run, built outputs deleted, downloads kept) | Building without network noise | free once made | not yet. Built (delete): `revisit/`, `plans/`, `blocks/`, `seacarve/`, `roadwidth/`, `imagery/fin*`, `share/`. Downloads (keep): `dem/`, `mapdata/`, `mapdata-mirror/`, raw `imagery/<source>`, `gravity/`, `airports/`, `turbines/`. Unsure: `roadz/`, `snowfield/`, `pagesdata/`, `vegetation/`: check the run downloads ~nothing |
| **Warm cache flights** (the same cache again) | The game side: mod and engine cost of what arrives, server nearly idle | 3 min | **tried** (chi-low50-w1) |
| **Cold cache flights** (fresh copy of `base`) | Everything incl. downloads: the acceptance test for a change | ~10 min, noisy | **tried** (chi-low50-c1) |
| **Headless profile of one job** (`profile_build.py`) | One build stage's code | seconds | not yet |

## Server levers (earthd options / switches)

Start with `earth-perf.sh start <cache>` (passes `start.py -- ...`; extra options to add there). One lever per run.

| Lever | What it tells us | Status |
|---|---|---|
| `--trees off`, `--buildings off`, `--sea off`, `--sidewalks off`, `--traffic off`, `--gas-stations off`, `--airports off` | Each feature's share of server CPU / RAM and of the game's frame cost | **tried** (180 s sweep): total CPU unchanged (server saturated, queued work fills it); trees / sea off take ~20 % off the main process; RAM unchanged. Drain-mode retest running |
| `--road-processes N` (desktop 3-6, lean 1) | Road tile throughput vs RAM (each process ~1-2.3 GB here) | **tried** 2 (no change in 180 s); 1 in drain mode running |
| `--workers N` (far-tile workers) | Far field throughput vs RAM / CPU | not yet |
| `--block-process`, `--near-visual`, `--detail-ring`, `--near-radii` | The near block's cost | not yet |
| `--lod-k`, `--far-radius`, `--global-far`, `--tex-far`, `BNGE_FAR_*` | Far field density and texture size: the "wider, coarser view" for flight | not yet |
| `--max-ram-gb N` / `BNGE_MAX_RAM_GB` | The memory limit and its tier (desktop / small < 20 / lean < 10 / emergency < 6 GB): how it degrades when short | not yet |
| `BNGE_BUDGET=small|lean|emergency`, `BNGE_LEAN=off`, `BNGE_TASKS_PER_CHILD` | A tier forced regardless of RAM | not yet |
| Outside cgroup `MemoryMax` (`systemd-run --user -p MemoryMax=...`) | Real RAM shortage (swap, OOM) as opposed to the server's own limit | not yet |
| `--pin`, `--load-boost off`, `BNGE_CATCHUP_LEND*` | CPU placement and the boosts (#1643) | not yet |
| `--deshadow off`, `--colormatch off` | Imagery analyses' CPU (comments: one thread busy for minutes on small machines) | not yet |
| `--download-ahead`, `--route-prefetch` | Loading ahead (a plane needs further ahead) | not yet |

## Game / mod levers

| Lever | What it tells us | Status |
|---|---|---|
| Graphics settings (kept fixed for comparable runs) | GPU vs CPU share. In flight GPU wait was ~1 ms: CPU bound | fixed |
| Mod settings (trees, traffic, distant traffic, ...) | Per-feature frame cost | to list |
| `core.frameMarks()` parts in perfcap (`mod_*` columns) | Which mod part leads each spike | **tried** |
