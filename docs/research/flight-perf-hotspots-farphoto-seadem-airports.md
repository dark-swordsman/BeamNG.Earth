# Server hotspots: FarPhoto.write, SeaDem.sample, airport plans in every process (2026-12-21)

Study of three far-tile hotspots that the earlier profiles named (see
[flight-perf-2026-12-19.md](flight-perf-2026-12-19.md), "State and next steps") and that upstream's open PRs do not
touch (checked 2026-12-21: no open PR by the owner changes `imagery.py`, `seacarve.py`, `airportgrade.py`,
`airportsmooth.py`, `runwaygeom.py`, `native/earthfast/src/fartex.rs` or `dmmatmul.rs`; `blockworker.py` only in
PRs 1697 / 1871, not the far-tile code).

Sources used, no new run on the test PC:
- the py-spy raw stacks of `chi-prof-keeprule` (Chicago, change 01 on, change 02 **not** on; 180 s replay, 64,041
  samples), read again with a new option, `tools/perfcap/stacks.py --under FUNC`, that splits a wrapper's inclusive
  time into what runs below it;
- the server logs of the drain runs `d-chi-kr-dtd1..3` and the profile `phx-prof1`;
- **local micro-benchmarks on the development PC** (Ryzen 7 5700X3D, the checked-in `earthfast.abi3.so`, VERSION 703),
  CPU time of single kernel calls. These are not server runs and not on the test PC. They show where the time goes
  inside a call, not what a player gets.

## Summary

| Hotspot | What it really is | Left after change 02 | Experiment | Status |
|---|---|---|---|---|
| `SeaDem.sample` (~30 % of far tiles) | **Not the sea.** 97 % of it is airport planning below it (`GradedRunwayDem` -> `AirportGrader._entry` -> `runwaygeom._smooth`). The sea code is 0.3 %, the DEM read about 3 % | same as airport plans | none of its own | profile mislabel, explained |
| Airport plans in every process (22 KORD plans a run) | each process plans the airports it meets once (by design: no shared cache); before 02 a plan was ~99 % the smoother's `D2'D2` matmuls | ~150-300 ms a process per large airport (local), about 3-7 core-s a Chicago run (~1 %) | A1 band `D2'D2` (exact, ~2/3 of what is left); A2 plans shared across processes in a run | proposed, not built: below drain mode's ~3 % resolution |
| `FarPhoto.write` (22 % of far tiles, ~6 % of all server samples) | one Rust call per far texture: season grade, rock shading, snow, BC1 DDS with mips. Not repeated work | unchanged by 02: ~30 % of far tiles (estimate) | F1 metres grid made only where it is read; F2 the half-size grade's upsample in one pass | proposed, not built: needs a kernel build; first bound it with `--season off` |

Two side findings:
- 73 of the 510 far textures in a Chicago drain run were made again after the snow state changed (56 at +40 s,
  17 at +69 s: "snow state changed (real): N far tiles to texture again"). That re-renders the whole photo. Winter
  only, and a latency trade-off, not an exact change: noted, not pursued.
- **After a teleport the old place's work keeps running.** `phx-prof1`'s recording starts at the O'Hare default
  spawn, then teleports to Phoenix. After the teleport the server kept planning KORD (19 plans in the run), made
  Chicago's snow table and placed Chicago 3D models. Anchor 1 stays kept (`ANCHORS_KEPT = 2`) and its queued far
  work is not dropped. A car player who teleports with the map pays this too. Not studied here; it is a candidate
  for the next measurement (see "LAN measurements").

## 1. SeaDem.sample

### Code and callers

`seacarve.SeaDem` (`server/seacarve.py`) wraps the far terrain's DEM sampler. In `sample()` it calls the wrapped
sampler, then either carves the sea floor (`SeaCarver.carve`, anchor far levels up to `CARVE_MAX_LEVEL`) or sinks
the DEM's sea band (`sink`, one `np.where`). Callers:
`blockworker.far_global_geometry` / `_far_geometry` and `earthd` (lines ~8238 / 8253), always over `_far_dem(...)`,
which is `AirportGrader.wrap(dem)` (a `GradedRunwayDem`) when airports are on and the level is graded
(`graded_level`: anchor L4 and finer; `graded_zoom`: global z13 and finer).

So `SeaDem.sample` is the outermost frame of every far-tile height read, and its inclusive time includes the
airport grading under it.

### What the profile shows below it

`stacks.py ~/.../chi-prof-keeprule/stacks.txt --pids pids.txt --role bnge:fartile --under SeaDem.sample`:

| Below `SeaDem.sample` (far-tile pool, 34.0 % of its samples) | Share |
|---|---|
| `GradedRunwayDem.sample` -> `AirportGrader.apply` (-> `_entry` -> `_plan`: 94 %) | 96.9 % |
| `GradedRunwayDem.sample` -> `Dem.sample` (the DEM read) | 1.7 % |
| `Dem.sample` direct (ungraded levels) | 1.1 % |
| `SeaCarver.carve` (the sea) | 0.3 % |

The same holds for Phoenix by every sign in its log, but its stacks are not on this PC, so that is **not verified**:
that run also planned KORD 19 times (the recording starts at O'Hare, above), next to 4 KGEU, 3 KLUF and 3 KGYR plans.

### Conclusion

There is no sea cost to remove. "SeaDem.sample ~30 % even inland" was airport planning (change 02 already removed
most of it). No experiment.

## 2. Airport plans made in every process

### Code and why

`airportgrade.AirportGrader` (`server/airportgrade.py`): `_entry(group)` plans a group of runways once per process
(`self._plans`, kept for the process's life, by design: "a dropped group planned again reads the DEM again ... a seam
between tiles built before and after"). Every pool process (far tiles, blocks, road tiles, far buildings, late) holds
its own grader (`blockworker.load_airports`), so each plans every airport it meets. The drain runs `d-chi-kr-dtd1..3`
each log **22 "planned KORD (4 runway(s))"** lines; none was a short-DEM re-plan.

`_plan` = `airportsmooth.Surface` (DEM over the group's grid) + `runwaygeom.plan_group` -> `plan` -> `fit`, a
bisection over `LAMBDAS` calling `_smooth` 7-14 times a runway. Before change 02, 99.5 % of `_plan` was `_smooth`,
mostly the `D2'D2` product made again for every lambda.

### Cost before and after 02

- Profile (`chi-prof-keeprule`, before 02): `_plan` 12.6 % of all server samples (far tiles 32 %, road tiles 20 %,
  far buildings 20 %, blocks 7.9 %).
- 02's drain runs saved ~16 core-s in total (far tiles 12). That is much less than 80 % of 12.6 % of ~610 core-s, so
  py-spy overstated the plans about 4x (its non-blocking samples count runnable threads waiting for a CPU on the
  4 pinned threads). Read py-spy shares as directions, not as sizes.
- **Local micro-benchmark, a real group:** KLAX (4 runways, one group), planned offline from the local DEM copy (a
  missing z15 tile read one zoom coarser, the same for both sides), cold `D2'D2` memo each time as in a fresh process:

| | wall per plan (3 runs) | CPU |
|---|---|---|
| 02 off | 814 / 751 / 731 ms | 1087 (first, with DEM decode) / 740 / 730 ms |
| 02 on (`BNGE_RUNWAY_DTD_MEMO=1`) | 171 / 144 / 146 ms | 285 / 143 / 145 ms |

  With 02 on and the memo cold, `dm_matmul` (the first `D2'D2` for each runway length) is ~100 ms of the ~150 ms;
  `dm_solve` ~13 ms; the DEM and `Surface` the rest. With a warm memo a 4-runway group plans in ~20 ms (synthetic
  runways).
- So after 02, 22 plans cost about 3-7 core-s a Chicago run on this PC, roughly 1 % of the run's ~600 core-s.

### Experiments (proposed, not built)

**A1. Band `D2'D2` without the matmul (`BNGE_RUNWAY_DTD_BAND=1`, Python, `runwaygeom._dtd`).** `D2'D2` is
pentadiagonal; every product in it is `c*c`, `2c*c` or `4c*c` with `c = 1/ds^2`. Making only the band would skip the
O(n^3) `dm_matmul`. Exact only if each band entry adds its 2-3 nonzero products in `dm_matmul`'s order. For this
transposed operand that order depends on numpy's iterator rules (`dmmatmul.rs` `k_inner`: pairwise or left to right).
Zero terms don't change a nonzero sum, and the result's signed zeros vanish in `eye + lam * dtd`. Proof would be a
test comparing the band build with `dnp.matmul` bit for bit for every n from 3 to 302 and a spread of `ds`. Saves
~100 ms a process for each runway length, about 2 core-s a Chicago run. **Not recommended now:** below what drain
mode resolves.

**A2. Plans shared across a run's processes (`BNGE_AIRPORT_PLAN_SHARE=1`).** The first process to finish a whole
plan (not short) writes it into the run's own folder (npz + JSON, never pickle). The key: the group's runway rows
(`_digest`), `PLAN_ZOOM_M`, the DEM release (`Dem.release`), `GROUND_V` and the code hash (`revisit.key`). The others
read it instead of planning. Within one run it gives the same plan as long as the DEM tiles don't change mid-run,
the same assumption today's "every process grades a runway the same way" already makes. It is not exact in the
strict sense when a tile changes between two processes' reads (today each process would then have its own plan).
Saves at most the ~1 % above. **Not recommended now**; it is the clean fix for upstream if airports ever cost more
(e.g. many airports in view from altitude), together with 02.

## 3. FarPhoto.write

### Code and callers

`imagery.FarPhoto.write` (`server/imagery.py`) is a thin wrapper over the Rust kernel `finish_far_photo`
(`native/earthfast/src/fartex.rs`). It releases the GIL and, in one call: season grade (`grade_at`), rock shading
(`rock_core`, `lib.rs`), road paint (anchor tiles), snow (`SnowLook.apply_core`), then `bc1fast::photo_dds` (linear
light, sharpened mips, BC1) written to the file. Callers: `blockworker._far_global_tile` (global far tiles, far-tile
workers), `blockworker` ~5449 (anchor far tiles in workers) and `earthd.finish_tile_texture` (the server's own
renders). One call per far texture; py-spy counts all of the Rust time as `FarPhoto.write` self time.

Profile (`chi-prof-keeprule`): 22.3 % of far-tile samples, 2.1 % of the main process: ~6 % of all server samples.
With 02 on, the far-tile pool loses most of its airport time, so `FarPhoto.write` becomes about 30 % of it
(estimate from the samples, not measured). In the drain run the far-tile workers made 510 far textures (log line
"imagery in the worker processes: 510 far textures").

Far textures are mostly **256 px** (`farfield.TEX_DEFAULT`: 256 at every level, 512 at one level in 64-cell mode;
512 with the 3D map open). `season.GRADE_HALF_PX = 512`: 256 px textures are graded at full size, 512 px and up on a
half-size copy plus an upsampled colour ratio.

### Where the time goes inside one call (local micro-benchmark)

CPU ms per call, synthetic photo, `finish_far_photo` exactly as `FarPhoto.write` calls it. Season from
`season.amounts_for("auto", 41.98)` on 2026-12-21 = full winter (fall gives the same times):

| px | DDS only | rock + DDS, flat ground | season + rock + DDS, flat | rock + DDS, steep ground |
|---|---|---|---|---|
| 256 | 0.6 | 0.6 | 3.6 | 4.9 |
| 512 | 3.1 | 3.1 | 10.4 | 18.3 |
| 1024 | 10.8 | 10.4 | 39.0 | 65.8 |

- **The season grade is ~80 % of the call** at 256 px on flat ground (3.0 of 3.6 ms), ~70 % at 512 px. In summer
  (`amounts` all 0) it is skipped, and the call is the DDS encode.
- Rock shading costs nothing on flat ground (an early exit in `rock_core`). On steep ground it is the biggest part
  (a mountain route, not Chicago).
- The DDS encode is small (0.6 ms at 256 px; this build has the ISPC BC1 kernels).
- Inside the grade (`season_img`, the same `grade_at`): at 512 px, 8.0 ms in all, of which `grade_full` on the
  half-size copy is ~2.4 ms and the rest (box down, then three `resize_f32` upsamples of the ratio and the multiply)
  ~5.6 ms. At 1024 px, 27.7 ms vs 33.1 ms for grading at full size: the half-size path saves little, because its
  upsample costs more than the grading it avoids.
- Inside `grade_full` at 256 px: the 17 x 17 metres grid is upsampled to the full 256 x 256 twice (`Metres::at` step
  1, for x and y), but only every f-th texel (f = 2 for far tiles: `noise_grid` 128) and two edge texels are read.

Nothing is computed twice for one texture. The cost is per texture, and the textures themselves are needed.

### Experiments (proposed, not built: they need an earthfast build)

**F1. Metres only where they are read (`fartex.rs` `grade_full` / `grade`).** Make `xm`, `ym` at step f with the
existing `resize_f32_sub` (its contract: the same values as the full upscale at those rows and columns), plus the
two texels `xm[0, 0]` and `xm[0, w-1]` for the texel size. Exact: the same sums per value. It skips about 3/4 of two
full-size resizes: an estimated 10-15 % of the grade at 256 px (estimate from the shapes, not measured).

**F2. The half-size grade's upsample in one pass (512 px and up).** The three `resize_f32` calls on the ratio planes
share their coefficients. Done in one pass over the 3 channels, with the zero-weight bilinear taps skipped, it gives
the same results: every sum adds the same nonzero terms in the same order, the ratios are finite and positive, and
adding `+0.0` to a sum that is never `-0.0` is exact. It matters only for 512 px+ textures (3D map open, one level).

A switch for either would be a Python env switch that picks the old or the new exported kernel
(`BNGE_GRADE_METRES_STEP=1`, `BNGE_GRADE_UPSAMPLE_FUSED=1`), with a test that runs both on random photos, grids and
every season and compares the bytes.

Upper bound for all of this: the whole grade is ~80 % of `FarPhoto.write`, so about 5 % of all server samples on
Chicago in winter, and py-spy overstates. F1 + F2 would take maybe a fifth of that. **Not worth a kernel build until
the bound below says the grade is worth chasing.**

## LAN measurements to run next (the test PC, drain mode)

All on the Chicago recording `chi-low50-r1`, 90 s cut, fresh `base` copy, 3 runs each. The baseline with 01 + 02
already exists (`d-chi-kr-dtd1..3`: 604 / 602 / 600 core-s, drain 112-116 s), but run a fresh one alongside if dev or
the PC changed. Command shape (the existing `drain.sh REC CUT RUN "ARGS" "ENV" NOTE`):

```sh
KD="BNGE_SPECS_KEEP_RULE=1 BNGE_RUNWAY_DTD_MEMO=1"
# 1. Profile with 01 + 02 on: the real shares after 02 (read with stacks.py --under)
EARTH_ENV="$KD" profile_run.sh chi-prof-kr-dtd chi-low50-r1
stacks.py stacks.txt --pids pids.txt --role bnge:fartile --under FarPhoto.write
stacks.py stacks.txt --pids pids.txt --role bnge:fartile --under SeaDem.sample
stacks.py stacks.txt --pids pids.txt --under AirportGrader._plan
# 2. Bound for F1/F2: the season grade off (changes the output: a bound, not a change)
drain.sh chi-low50-r1 90 d-chi-kd-season-off1 "--season off" "$KD" "bound: season grade off"   # x3
# 3. Bound for A1/A2: airports off with 02 on (what any further airport work could save at most)
drain.sh chi-low50-r1 90 d-chi-kd-airports-off1 "--airports off" "$KD" "bound: airports off, 01+02"   # x3
```

Underneath, `drain.sh` runs `perfcap.py replay --rec <recording> --out <run> --seconds 90 --drain --drain-max 900
--cache cold` against a server started with `start.py -- --status-interval 1 --cache-dir <fresh base copy> <ARGS>`
and the env `<ENV>`.

How to read them: compare `server.cpu_core_s`, the `bnge:fartile` core-s, `drain.drain_s` and
`world.terrain_ready_s` with the baseline (`perfcap.py compare`). Build F1/F2 only if `--season off` saves clearly
more than the ~3 % noise. Build A2 only if `--airports off` saves clearly more than that **on top of 02**.

4. (Optional, the teleport side finding) The Phoenix recording `phx-low50-r1` starts at O'Hare and teleports. Count
   the old anchor's work after the teleport: KORD plans and Chicago log lines after the teleport's `perf hitch ...
   at 33.49...` line. One drain run with 01 + 02 is enough to size it. If it is large, the experiment is to drop or
   deprioritise a left anchor's queued far work. That helps every car player who teleports.

## Bound runs (2026-12-22)

Run as planned above, 3 each, interleaved, with a fresh baseline (commit `5988c9fb7`, 01 + 02 on). Means:

| | 01 + 02 | `--season off` | `--airports off` |
|---|---|---|---|
| server core-s | 542 (539-545) | 527 (526-528) | 505 (498-510) |
| far tiles core-s | 121 | 111 | 114 |
| first ground block (s) | 18.3 | 17.9 | **10.6** |
| drain after the cut (s) | 103 | 101 | 89 |

- **Season grade: at most 3 %.** F1 and F2 would get a part of that, so they are dropped.
- **Airports: up to 7 %, and ~8 s of the first ground.** More than the ~1 % estimated above. O'Hare's plans took ~7.7 CPU-s a run even with
  02 (43 without), and the first block waits for one. A1 (the band) was built: [change 08](flight-perf-08-runway-dtd-band.md).
- **The airports-off core-s and drain are an upper limit.** A replay sends the game's messages at their recorded times. Here the
  "commit" of the teleport came before the slower server was ready and was ignored ("commit of unknown anchor"), so the server kept both places'
  work. With airports off it was ready in time and dropped the old place's.
- **The teleport side finding above is therefore probably a replay effect.** In game the mod commits after the server says ready, and the
  server has code that drops the old place's queued work. One Phoenix run (`d-phx-bd1`) shows the ignored commit and no drop. Not checked in game.
- The new profile (`chi-prof-kr-dtd`) gives airport plans 3.2 % of all samples, 73 % of that in `_dtd`. `FarPhoto.write`: 3.1 % of
  all, 13.9 % of the far tiles.

## What was not verified

- No run on the test PC, and nothing measured in game. All the numbers above are re-reads of the 2026-12-19 profiles
  and logs, or local single-call micro-benchmarks.
- Phoenix's `SeaDem.sample` share being airport planning: inferred from its log (19 KORD plans), stacks not on hand.
- The post-02 shares (`FarPhoto.write` ~30 % of far tiles, airport plans ~1 %) are estimates.
- F1, F2, A1 and A2 are not built. Their savings are estimates from the kernels' shapes, and their exactness claims
  are arguments, not tests.
- The KLAX plan timing used a DEM wrapper that reads one zoom coarser where a z15 tile was missing locally, so the
  plan is not the server's plan for KLAX. Its timing is representative; its output is not.
