# Old and new, recorded twice with everything written down (2026-12-26)

The eight places again, in both versions, two rounds. This time the vehicle is a floating cube, and the game, the server and the film share one clock,
so any film can be drawn again in another way without driving again.

- **PC:** i7-7700K (4 cores / 8 threads), 31 GB RAM, RTX 2080 SUPER, Linux. BeamNG.drive 0.41.0.0.
- **Old:** the commit our branch starts from (`8c09ea1d6`), its own kernel, no memory limit set.
- **New:** `cea9241d0`, our kernel, all our switches on, `--max-ram-gb 8`.
- **How:** each version visits the eight places in one session, from a cold cache: teleport and load (up to 4 minutes), a scripted drive (1.5 km,
  I-25 5 km) that waits where the world isn't there yet, then a parked look. Noon, clear sky, 1080p60.
- **Order:** round 1 ours first, round 2 the original first. Round 2 also starts at Manhattan instead of I-25. All 32 drives worked on the first try.

## The drive

Each cell is: old, round 1 / round 2 → new, round 1 / round 2.

| Place | Time for the route, s | Server memory, peak GB | Server CPU, % of one core | Frames a second | Slowest 1 % of frames, ms | Frames over 50 ms |
|---|---|---|---|---|---|---|
| I-25, Colorado | 161 / 161 → 161 / 161 | 15.4 / 20.2 → 4.3 / 5.6 | 309 / 258 → 202 / 207 | 108 / 105 → 106 / 105 | 18 / 21 → 19 / 19 | 9 / 13 → 2 / 1 |
| Chicago | 103 / 106 → 96 / 96 | 20.2 / 22.1 → 4.9 / 5.0 | 356 / 352 → 252 / 263 | 98 / 98 → 84 / 86 | 22 / 22 → 25 / 25 | 8 / 5 → 2 / 5 |
| Manhattan | 96 / 96 → 96 / 96 | 22.5 / 17.3 → 5.0 / 4.7 | 361 / 357 → 203 / 211 | 75 / 90 → 70 / 70 | 30 / 23 → 32 / 32 | 10 / 8 → 4 / 15 |
| Los Angeles | 99 / 100 → 96 / 96 | 23.2 / 23.4 → 5.7 / 5.4 | 339 / 356 → 208 / 217 | 93 / 100 → 89 / 90 | 28 / 21 → 26 / 24 | 9 / 8 → 6 / 3 |
| Phoenix | 96 / 96 → 96 / 96 | 21.6 / 22.6 → 5.3 / 5.6 | 291 / 286 → 235 / 204 | 86 / 89 → 92 / 92 | 28 / 26 → 24 / 22 | 17 / 10 → 1 / 0 |
| London | 96 / 104 → 96 / 96 | 23.0 / 22.7 → 6.0 / 5.2 | 358 / 343 → 249 / 266 | 87 / 89 → 76 / 76 | 27 / 28 → 33 / 31 | 7 / 14 → 9 / 7 |
| Innsbruck | 286 / 396 → 96 / 96 | 23.7 / 24.0 → 6.0 / 6.5 | 413 / 422 → 230 / 220 | 98 / 106 → 84 / 83 | 21 / 17 → 28 / 26 | 14 / 9 → 5 / 5 |
| Tokyo | 302 / 312 → 96 / 96 | 25.1 / 23.7 → 7.1 / 6.9 | 413 / 410 → 362 / 356 | 100 / 104 → 105 / 107 | 20 / 19 → 18 / 18 | 36 / 24 → 2 / 1 |

- **Memory:** 15 to 25 GB in the original, 4 to 7 GB in ours, in both rounds.
- **CPU:** ours uses less everywhere, 12 to 48 % less. All eight threads together are 800 %.
- **Waiting:** the original had to stop for missing roads in Innsbruck and Tokyo in both rounds (3 to 4 times the time). Ours never stopped, but
  see Tokyo below: there that is not a win.

## Why ours shows fewer frames a second in the cities

In Chicago, Manhattan, Los Angeles, London and Innsbruck ours is 5 to 22 % lower, in both rounds. The likely reason is that it has more to draw:

- In those five, ours began the drive with the whole distant view loaded (372 to 433 tiles) and 5,000 to 10,600 trees. The original had 200 to
  350 distant tiles, still loading, and 0 to 1,900 trees, after the same 4 minutes.
- **Where both began fully loaded, ours is not slower:** Phoenix in both rounds (86 / 89 → 92 / 92) and I-25 in round 2 (105 → 105).
- **Checked in two of the five** with up to 15 minutes to load before the drive, one run each, not filmed:

| | Loading finished after, s | Trees at the start | Frames a second | Frames over 50 ms | Server memory, peak GB |
|---|---|---|---|---|---|
| Chicago | 617 → **151** | 8,737 → 8,737 | 92 → 92 | 10 → 3 | 18.5 → **4.8** |
| Innsbruck | not in 900 → **181** | 835 → 10,640 | 102 → 89 | 18 → 2 | 21.1 → **5.6** |

- **Chicago, both fully loaded: the same frame rate.** Ours was loaded four times sooner.
- **Innsbruck is still not a like-for-like pair:** after 15 minutes the original had 835 of the 10,640 trees. The lower rate there fits the extra trees,
  but that is not proven. Manhattan, Los Angeles and London were not checked this way.

## Tokyo: our weak spot

Ours is faster in Tokyo only because less is there. It began the drive with 50 of 454 distant tiles in round 1 and 150 of 484 in round 2, against 850 of
1,143 and 950 of 1,202 in the original, and had no trees. More than four minutes after the drive it was still loading; the original had finished. In round 1 ours
also had none of the 33 road tiles during the drive, the original 18. On the list for the [fresh pass](handoff-plan.md).

## A bug in both versions

A few distant bridge tiles always fail (`brfar`, `ValueError`) and are asked for again: in round 1, 4 tiles, 697 tries and 37 s of work in ours. Three of the
four fail in the original too.

## The jumping frames in the older films

The films of 2026-12-25 jump back and forth. That was our recorder, not the game and not the video encoder: a picture the game had just handed over could
still hold what was there about 40 ms earlier, for up to 20 ms. Recording on the game's own graphics card did not help.
The game now draws its frame number into a corner that the film covers, and the recorder waits a little and checks it. In all 32 drives no picture goes
backwards. In round 2 up to 5 % of moments in the slow cities show the same picture as the moment before.

The recorder costs no measurable frame rate (93.2 against 93.0).

## What is recorded

For every clip: each frame's time and what it was spent on, every message, tile shown and ground swap in the game, every server job (asked, started,
finished, by which process), memory and CPU of each process, the graphics card's load, and the versions used.
