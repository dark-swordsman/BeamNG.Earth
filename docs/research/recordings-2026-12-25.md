# Old and new, filmed side by side (2026-12-25)

What a player sees and what it costs, in eight places: the original code against ours with every switch on.

- **PC:** i7-7700K (4 cores / 8 threads), 31 GB RAM, RTX 2080 SUPER, Linux.
- **Old:** the upstream commit our branch starts from (`8c09ea1d6`), its own kernel, no memory limit set.
- **New:** `ba8e0f0c6`, our kernel, all our switches on, `--max-ram-gb 8`.
- **How:** one game session per version, started from the same cold cache, visiting the places in the order below. At each: teleport and
  load ("arrive"), a scripted drive (1.5 km, I-25 5 km) that waits where the world isn't there yet, then a parked look round. Noon, clear
  sky, 1080p60, encoded on the graphics card. One run each, so small differences mean nothing.

## The drive

| Place | Time for the route, s | Server memory, peak GB | Server CPU, core-s | Frames a second, mean | Frames over 50 ms, a minute |
|---|---|---|---|---|---|
| I-25, Colorado | 325 → **162** | 17.6 → **4.3** | 1,087 → **332** | 82 → 89 | 12 → 7 |
| Chicago | 112 → **96** | 19.6 → **5.6** | 400 → **244** | 61 → 65 | 20 → 14 |
| Manhattan, in the session | 114 → **97** | 21.3 → **6.8** | 393 → **203** | 48 → 54 | 57 → 25 |
| Manhattan again, both first in a session | 98 → 99 | 15.4 → **5.5** | 323 → **193** | 46 → 53 | 38 → 27 |
| Los Angeles | 96 → 96 | 22.0 → **7.5** | 307 → **223** | 54 → 65 | 35 → 18 |
| Phoenix | 96 → 96 | 21.2 → **7.6** | 266 → **171** | 59 → 73 | 22 → 9 |
| Innsbruck | 205 → **96** | 22.9 → **8.6** | 870 → **226** | 76 → 68 | 16 → 11 |
| London (ours first in a session, the original sixth) | 107 → **98** | 22.4 → **5.9** | 359 → **246** | 53 → 54 | 36 → 25 |

- Memory is PSS plus swap of all the server's processes. CPU is over the whole clip, so a longer drive counts more.
- The frame rate in Innsbruck is lower in ours: the original drives through a street whose trees and sidewalks haven't loaded.
- London was filmed twice in ours: the first time was at night by a mistake in the filming script. The places before it differ, so the
  pair is less fair than the others.
- **Tokyo doesn't count yet.** In both clips of ours the buildings, sidewalks and road paint never came; the original shows them. The
  first finished ground block took 194 s after the teleport in ours, 55 s in the original. Being looked into.

## What it shows

- **The world is there sooner.** 40 s after the teleport to Manhattan ours shows the finished street, the original an empty plain.
  Through whole drives the original lacks trees, sidewalks and road paint that ours has.
- **The 8 GB limit is passed in a long session.** Our peak grows from place to place: 4.3, 5.6, 6.9, 7.8, 8.0, 8.6 GB (arrival or drive,
  whichever is higher). Block and road processes go from ~0.6 to 1.2-1.4 GB each, while the caches they report are only 0.1-0.2 GB at the
  end, and one went from 1.7 only down to 1.1 GB when it dropped them all. The original's processes grow in the same way.
  A tour of the eight places with a memory breakdown shows two causes: the road planner keeps its notes on the last 6 regions (~30 km each)
  and the last 12 bridge and tunnel stores, however far away they are, and memory freed in small pieces can't be handed back while the
  process lives. `BNGE_LEFT_REGIONS=2` (off by default) lets the notes on far regions go after a minute unused; being measured.

## Differences that are not ours

- **The car is wrecked on I-25 and in Innsbruck in both versions.** I-25 has a bridge that hangs too low.
- **Manhattan's sidewalks were dark in ours, light in the original: live weather.** New York had rain until shortly before ours was
  filmed and was dry when the original was. The mod darkens its own sidewalk and curb meshes on wet ground, while city roads, which are
  terrain, stay as they are. Filmed again with that look off in both, the sidewalks are the same.
