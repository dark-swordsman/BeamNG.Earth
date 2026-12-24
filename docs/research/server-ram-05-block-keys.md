# Server RAM 05: finding kept terrain blocks after a restart

2026-12-23. Follows finding 4 of [report 03](server-ram-03-repeated-work.md). Code is on the branch `perf/repeat-work`, every part off by
default. Unit tests only so far: **no server run has been made, so nothing here is a measured gain.**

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

## Not verified

- No server run. The first warm run is expected to miss still, because of the photo verdicts; the second should hit.
- That blocks hold nothing unkeyed beyond these datasets. `BNGE_BLOCK_VERIFY` tests this for one route.
- Three tests in `test_env_keys.py` fail, as they did before this branch: earlier fork switches are not in its lists. The new switches are.
