# Big test in the game: cold Chicago, everything on against the original

2026-12-24. i7-7700K (4 cores / 8 threads), 32 GB, the game running on the same PC. Commit 362778e09 with our own build of the Rust kernels.
Route `chicago_street17` (6.5 km through downtown at 17 m/s) from the base cache, so nearly everything is made during the drive.
Two rounds, the three setups in turn. The engine patches are on in all of them.

- **8 GB**: every switch in [the index](optimizations-index.md) that helped, server and mod, `--max-ram-gb 8`.
- **16 GB**: the same with `--max-ram-gb 16`.
- **Original**: the fork's code with the switches off, no memory limit. One switch was on here too: `BNGE_LIDAR_PLAN_WAIT=30`, which the
  drive script always sets so that every run plans from the same lidar.

| | 8 GB (runs 1, 2) | 16 GB (runs 1, 2) | Original (runs 1, 2) |
|---|---|---|---|
| Server CPU, core-seconds | 1,034, 1,030 | 1,120, 1,125 | 1,857, 1,988 |
| Server memory, peak MB (PSS) | 6,936, 7,418 | 10,256, 11,230 | 15,464, 15,378 |
| Frames a second, mean | 84.9, 82.3 | 77.9, 79.0 | 80.3, 80.3 |
| Slowest 1 % of frames, ms | 24.3, 22.8 | 26.6, 25.8 | 26.3, 27.6 |
| Hitches over 50 ms a minute | 3.5, 5.0 | 6.7, 4.9 | 8.4, 8.3 |
| World ready after the teleport to the start, s | 11.0, 9.0 | 11.1, 11.3 | 23.1, 21.2 |
| Terrain block ready, median s | 7.6, 6.3 | 8.0, 7.7 | 18.1, 18.8 |
| Terrain block ready, 95 % s | 52, 54 | 57, 58 | 118, 117 |
| Road tile ready, median s | 6.0, 5.4 | 5.5, 6.2 | 11.2, 13.1 |
| Road tile ready, 95 % s | 20, 16 | 15, 15 | 54, 54 |
| Drive paused for the world, s | 15, 18 | 23, 22 | 100, 114 |
| Road tiles not ready in time | 0, 0 | 0, 0 | 5, 5 |

The original's second run had the car set back once, so by our own rule it does not count; its numbers are shown because they agree with
the first. No run logged a server error.

What it says:

- 8 GB against the original's run that counts: 44 % less server CPU, about half the memory, the world ready in half the time or less.
- The 8 GB limit costs nothing here against 16 GB. It used a little less CPU; the reason was not looked into.
- Mean frame rate moved by a few frames a second, about as much as two runs of one setup differ. Fewer hitches than the original in both rounds.

Not shown by this: other cities, warm caches, long drives, 16 threads, Windows, or how the world looks.
