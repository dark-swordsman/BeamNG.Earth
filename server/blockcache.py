"""The graded terrain blocks kept on disk (2026-11-12): a cached place's block comes back in a fraction of a second
instead of being built again (heights: DEM, sea floor, road grading, arch raise; then land cover and paint: a warm
teleport's median graded block took 6.7 s on the PC), and a moving block builds only its new strip of chunks, whichever
process built the others and in whichever session.

What is kept (earthfast blockstore.rs; files in <cache>/blocks):
- the float64 surface heights per 128 m lattice chunk (heightmap.ChunkCache's unit, CHUNK samples): pointwise
  (heightmap.surface_u), so a chunk serves every block of the anchor over it. Exact: the land cover's slope and the
  tunnel holes read the heights themselves, and a rounded height flips samples there.
- per block centre, the material index (after the layer fold, before the tunnel holes), the tunnel holes and the rest
  of the block's info. The paint is not pointwise (its affine grid is the block's, the slope's edge is the block's,
  the cells read are those under the block), so it is kept per block; blocks sit on the 128 m grid of a snapped
  anchor, so a place visited again or a road driven again asks for the same ones.

Keys are content addresses of everything the output depends on (a wrong hit is worse than a miss): FORMAT; the code
(revisit.code_key: the cached items' module closure, the native module and the BNE_* switches; and earthd.py, whose
own copy of the build runs a teleport's first block); the plans' and facts' formats; the map data's versions
(MapData.versions); the anchor (frame) and the DEM zoom; the lattice (heightmap.SQUARE, CHUNK); the settings that change
output (grading, road widths, surface, sea, airports and their OurAirports snapshot, tunnel lids, roads in the ground,
the road lift); every BNGE_* environment setting but those that change no output (_ENV_IGNORED); for a chunk the bus
station yards near it (they level the ground) and for a block its centre, size and height quantum, its chunks' keys and
the fuel, frontage and bus pads near it (surface.Surface.pad_digest); for both the photo's road surface verdicts this
run uses round them (roadsurf.area_tags: they change the plans and the paint).

Only complete builds are kept: no revisit.fault() during the build (a download that failed, a map cell or land cover
not there yet: the hooks every revisit item uses), every cell whose plans reach the block known complete
(grading.plans_complete), the surface complete, no chunk from the memory computed in a short build (ChunkCache.dirty),
and the keys' inputs (versions, pads) the same at the end as at the start. A short build's chunks stay in memory only,
marked dirty. Written in the build's thread once its own files are (~10-25 ms for
a whole block, a few ms for a moved block's new strip). The folder is cut back to MAX_MB (BNGE_BLOCKCACHE_MB, set by earthd from the cache
cap: budget_mb) at the server's start and by each process after it wrote a tenth of that (on a thread), least
recently used first.

An older generation's block (revisit.stale: the server shows a place's last version while the current one is built)
is found through the place's "latest" note: beside the files, <hex>.latest.json per block place (its key: every part
but the code, the plans' format and the pads, which arrive during a session: a block's first build of a run has none
of them, and its key is not the one the last run kept it under), naming the last block kept there, its generation
(code id, plans format) and its chunks' keys (Build.finish writes it, Build.stale_hit reads it). Its heights come
straight from the disk, never into the anchor's chunk memory (the current build computes its own). Notes untouched
for LATEST_DAYS go at the server's start (prune).

BNGE_BLOCKCACHE=off: nothing read or kept (A/B).
"""
import hashlib
import json
import logging
import os
import threading

import numpy as np

import fast
import heightmap
import keywhy
import revisit

log = logging.getLogger("earthd.blockcache")

FORMAT = 1                  # bump when what a file holds changes without a code change the code key sees
SUBDIR = "blocks"
NATIVE = 269                # earthfast's blockstore kernels
HEIGHTS_LEVEL = 1           # zstd: 4.90 bytes a sample at 1, 4.85 at 3 (the low mantissa is noise), half the time
BLOCK_LEVEL = 3
PAD_MARGIN_M = 250.0        # m round a chunk / block whose pads are in its key (a yard's levelling blends out within it)
LOW_WATER = 0.9
KEEP_S = 600.0              # files used this recently are never pruned
LATEST_EXT = ".latest.json"  # a block place's note of the last block kept there (Build.stale_hit)
LATEST_DAYS = 90.0          # ... removed when not written or read for this long (prune)
SHARE_OF_CAP = 0.1          # budget_mb: this share of the cache cap ...
MIN_MB, MAX_MB_CAP, DEFAULT_MB = 500.0, 4000.0, 2000.0     # ... within these (DEFAULT_MB: no cap given)


def _on():
    return os.environ.get("BNGE_BLOCKCACHE", "on").strip().lower() not in ("off", "0", "no", "false")


def max_mb():
    try:
        return float(os.environ.get("BNGE_BLOCKCACHE_MB", "") or DEFAULT_MB)
    except ValueError:
        return DEFAULT_MB


def budget_mb(cap_bytes):
    """The folder's limit (MB) for a cache cap of cap_bytes (None: no cap): SHARE_OF_CAP of it within MIN_MB-MAX_MB_CAP."""
    if not cap_bytes:
        return DEFAULT_MB
    return float(min(MAX_MB_CAP, max(MIN_MB, SHARE_OF_CAP * cap_bytes / 1e6)))


def configure(cap_bytes):
    """earthd, before its worker processes start: the folder's limit for them all (BNGE_BLOCKCACHE_MB)."""
    os.environ["BNGE_BLOCKCACHE_MB"] = f"{budget_mb(cap_bytes):.0f}"


def folder(cache_dir):
    return os.path.join(cache_dir, SUBDIR)


def prune(cache_dir, max_bytes=None, keep_s=KEEP_S):
    """The folder cut back (least recently used first). -> (files removed, bytes left)."""
    fast.require(NATIVE, "terrain block cache")
    mb = max_mb() if max_bytes is None else max_bytes / 1e6
    prune_latest(cache_dir)
    return fast._ef.blockstore_prune(folder(cache_dir), int(mb * 1e6), LOW_WATER, float(keep_s))


def prune_latest(cache_dir, days=LATEST_DAYS, now=None):
    """The block places' "latest" notes not written or read for days removed. -> how many."""
    import time
    now = time.time() if now is None else now
    n = 0
    try:
        subs = os.listdir(folder(cache_dir))
    except OSError:
        return 0
    for sub in subs:
        d = os.path.join(folder(cache_dir), sub)
        try:
            names = [x for x in os.listdir(d) if x.endswith(LATEST_EXT)]
        except OSError:
            continue
        for x in names:
            try:
                if now - os.path.getmtime(os.path.join(d, x)) > days * 86400.0:
                    os.remove(os.path.join(d, x))
                    n += 1
            except OSError:
                pass
    return n


# BNGE_* settings that change no block (this cache's own, diagnostics, scheduling, networking, the per-run ids): every
# other one is in the keys
_ENV_IGNORED = frozenset({
    "BNGE_BLOCKCACHE", "BNGE_BLOCKCACHE_MB", "BNGE_PLAN_RUN", "BNGE_ROADZ_SESSION", "BNGE_TRACEMALLOC", "BNGE_SAMPLE",
    "BNGE_STACK_DUMP_S", "BNGE_NETLOG", "BNGE_NETSTATE", "BNGE_DEM_STATS", "BNGE_FACTS_LOG", "BNGE_SPECS_LOG", "BNGE_SPECS_KEEP_RULE", "BNGE_RUNWAY_DTD_MEMO", "BNGE_RUNWAY_DTD_BAND",
    "BNGE_SHARED_TABLES", "BNGE_MAP_RELEASE", "BNGE_MAP_COUNT_MEMOS", "BNGE_MAP_COUNT_LEAN", "BNGE_L0_OWN_CELLS", "BNGE_MAP_MAPPED_FREE", "BNGE_CIP_LEAN", "BNGE_LAZY_TAGS",
    "BNGE_LANE_ARRAYS",       # (laneparts: a road layer's lane parts as arrays, the same rows)
    "BNGE_CIP_DROP_ROADS",    # (mapdata: how long a cell's raw roads stay in memory)
    "BNGE_GRID_AGAIN",        # (genground: the last block's positions made again, the same bits)
    "BNGE_GRID_STRIPS",       # (genground: a square's positions some rows at a time, the same bits)
    "BNGE_LAYER_KEPT",        # (layerkept: cheap tables only on the layers read last, the same tables)
    "BNGE_GEO_INPUTS_KEPT",    # (blockworker: how many tiles' skin inputs stay in memory, read again from the same files)
    "BNGE_GRADESEP_IDS",       # (gradesep: a layer's ids not copied beside its rows (no reader))
    "BNGE_RANGE_MEM_MB",       # (rangeread: how many downloaded blocks stay in memory, read again from the same files)
    "BNGE_RULE_ROWS",          # (mapgeom: a rule table's rows by offsets, the same rows (test_layerkept))
    "BNGE_TAG_GROUPS",         # (leangroups: a tag file's row groups packed, the same values (test_layerkept))
    "BNGE_BUS_ITEMS_LEAN",     # (busstations: a remembered row's form, the same rows given (test_layerkept))
    "BNGE_ID_ROWS",            # (idrows: which rows have an id, the same answers (test_layerkept))
    "BNGE_RANGE_ROWS",         # (roads: equal range rows kept once, the same values (test_layerkept))
    "BNGE_WORK_MB",            # (memcaps: how much memory a process is planned to need, never what is made)
    "BNGE_GPU_LEAN",           # (gpu.rs: how the GPU device asks the driver for memory, never what it makes)
    "BNGE_CHAIN_SORTED",       # (grading: the same chains joined, found along x (test_layerkept))
    "BNGE_PAINT_LEAN",         # (surface: a photo painted in place, the same pixels (test_paintlist))
    "BNGE_ROWS_LISTS",         # (roads: a layer's rows in lists, the same rows (test_layerkept))
    "BNGE_LEAF_MAPPED",        # (winterpacks: the leaf grid mapped from a file, the same values (test_winterpacks))
    "BNGE_SNOW_DROP",          # (snowfield: a cell's snow ground read again when needed, the same values (test_snowfield))
    "BNGE_AIRPORTS_MAPPED",    # (airports: the main process's runway rows from the mapped file, the same rows (test_sharedtables))
    "BNGE_RESULT_FREE",        # (revisit: a job's result let go after its last use; the same results (test_revisit))
    "BNGE_PHOTO_LEAN",         # (photolean: finished photos held small, the same pixels (test_photolean))
    "BNGE_VEG_LEAN",         # (vegetation: large grids let go after their last use, the same trees (test_photolean))
    "BNGE_COVER_LEAN",         # (paintpar.rs: the ground photo painted with smaller working grids, the same photo (test_paintpar, test_photolean))
    "BNGE_KERNEL_LEAN",        # (fartex.rs, gradebins.rs: smaller working arrays, the same bytes (test_kernel_lean))
    "BNGE_SPEED_ROWS",         # (speedrows: a cell's speed sign rows held in a few arrays, the same rows (test_layerkept))
    "BNGE_FRESH_MB",           # (memwatch: idle large workers replaced by fresh ones after a teleport (test_memwatch))
    "BNGE_PLAN_PATIENT",       # (earthd: road plans the main process needs are waited for longer in a worker, the same plans (test_plan_patient))
    "BNGE_LEFT_REGIONS",       # (leftregions: what a place left behind held goes, made again the same (test_leftregions))
    "BNGE_SHARE_TEXTS",        # (sharetext: one string for equal texts, the same values (test_layerkept))
    "BNGE_RAIL_KEPT",          # (railprofile: how many railway heights stay in memory, made again the same)
    "BNGE_CHUNK_GEO_KEPT",     # (heightmap: how many chunks' coordinates stay in memory, worked out again the same)
    "BNGE_LAYER_KEPT_AT",     # (layerkept: the same, a number for each of the bigger tables)
    "BNGE_LAYER_ADOPT",       # (roadlayercache: a layer just written reads its arrays from the file, the same bytes)
    "BNGE_EMPTY_COLUMNS",     # (textcodes: a column of None alone as one value, the same column)
    "BNGE_ROAD_ENDS",         # (roads: which roads end at a point, as numbers, the same answers)
    "BNGE_TEXT_CODES",        # (textcodes: a layer's text columns as their distinct texts, the same values)
    "BNGE_PLACES_BUS", "BNGE_ROADS_SPLIT_KEPT", "BNGE_NEAR_KEPT",
    "BNGE_SEA_ONCE",
    "BNGE_SEA_WINDOWS",
    "BNGE_SKIN_STATE_HOLD",
    "BNGE_ROADS_ONCE",
    "BNGE_LANE_JOINTS",
    "BNGE_LANE_ROWS",
    "BNGE_MEMWATCH_LIGHT",
    "BNGE_RIVER_CLEAR",
    "BNGE_COVER_BOXES",
    "BNGE_TUNNEL_SPOT",
    "BNGE_FARTRACE",
    "BNGE_SERVER_CORES", "BNGE_SERVER_CORE_CLASS", "BNGE_BUDGET", "BNGE_SHED_MB", "BNGE_DUCKDB_THREADS", "BNGE_DEM_MEM_TILES",
    "BNGE_MAPDATA_MB",
    # (fork experiments: what the caches keep and when freed memory goes back, never what is made)
    "BNGE_MEM_CAPS", "BNGE_MEM_CAP_MB", "BNGE_MEM_ADMIT", "BNGE_MEM_LAYOUT", "BNGE_LAYOUT", "BNGE_WATCH_LATE",
    "BNGE_CACHE_LOG_S", "BNGE_MAP_STATS", "BNGE_MMAP_KB", "BNGE_TRIM_S", "BNGE_TRIM_JOB_S", "BNGE_SHED_MORE",
    "BNGE_DEM_MIRROR_MB", "BNGE_DEM_MIRROR_ZSTD", "BNGE_PEERS", "BNGE_SHARE_PORT", "BNGE_SHARE_WAIT_S",
    "BNGE_SHARE_PREFETCH_M", "BNGE_SHARE_BPS", "BNGE_NET_MBPS", "BNGE_NET_LATENCY_MS", "BNGE_CDN_BASE",
    "BNGE_CDN_SWITCH", "BNGE_ROAD_TILE_TIMEOUT", "BNGE_SWITCH_MS", "BNGE_CATCHUP_LEND", "BNGE_VIEW_PENALTY",
    "BNGE_WARM_READ", "BNGE_RANGE_PAR_BLOCKS", "BNGE_HELPER_RADIUS_M", "BNGE_FIN_WORKER", "BNGE_PROVISIONAL_FOLLOW_S",
    "BNGE_TELEPORT_FULL", "BNGE_PROV_HERE", "BNGE_FAST_BASE_V", "BNGE_PHOTO_PNG", "BNGE_NO_BASE_PACK",
    "BNGE_CDAE_PLAIN", "BNGE_BAKE_FETCH", "BNGE_PRECACHE_LIDAR_WAIT", "BNGE_MCP_URL",
    # (the bridge-ahead lane's kill switch, deckspans.LANE_ON: only which road tile starts first, Codex r304 P1)
    "BNGE_BRIDGE_LANE",
    # (where the lock and claim files are: xproc.local_locks, the switch and its decision for the workers)
    "BNGE_LOCKS_LOCAL", "BNGE_XPROC_LOCAL", "BNGE_XPROC_ROOT",
    # (the run's snapshot of Mapterhorn's binding and file list: which copy of the files on disk, keyed as those are)
    "BNGE_MT_START_BINDINGS", "BNGE_MT_START_LIST",
    # (a run's shared memory names and paths, set by earthd for its workers; memory budgets and process scheduling)
    "BNGE_MEMTABLE", "BNGE_CACHE_DIR", "BNGE_SERVER_LOG", "BNGE_REPORT_URL", "BNGE_MEMWATCH", "BNGE_MEMWATCH_S",
    "BNGE_MEMATTR_S", "BNGE_MAX_RAM_GB", "BNGE_TOTAL_GB", "BNGE_LOW_FREE_GB", "BNGE_TREE", "BNGE_TREE_MB",
    "BNGE_ROTATE_MB", "BNGE_CGROUP_MEM", "BNGE_EMERGENCY_TRIM", "BNGE_IDLE_SHED_S", "BNGE_LEAN", "BNGE_LEAN_POOLS",
    "BNGE_LEAN_PROCS", "BNGE_POOL_EXTRA_IDLE_S", "BNGE_TASKS_PER_CHILD", "BNGE_WIN_TRIM", "BNGE_HUNG_DUMP_S",
    "BNGE_NETLOG_STACK", "BNGE_IMG_HOST_POOLS", "BNGE_CACHE_WALK_DELAY_S", "BNGE_SMALL_COMPACT", "BNGE_AHEAD_BATCH",
    "BNGE_PREFETCH_SPARE", "BNGE_FULL_PIN_GAME", "BNGE_PHOTO_PROCESS", "BNGE_IGN_RATE", "BNGE_CATCHUP_LEND_NORMAL",
    "BNGE_LIDAR_THREADS", "BNGE_LIDAR_CLAIMS",
    # (which process pool runs a road job, and the pools' shape, never what the job builds: the same job and arguments
    # in any process, and which process gets a job is timing's in every setting. No server start sets one, so a
    # default install's keys and place notes stay 1.11.0's. tests/test_env_keys.py ENV_INVENTORY classifies every
    # BNGE_* read, each with its reason; Codex r294-livelate)
    "BNGE_LIVE_LATE", "BNGE_LATE_PROCS", "BNGE_ROAD_SLOTS",
    "BNGE_ROADSURF_T0",     # (the run's start for the road surface verdicts: their digests are in the keys)
    "BNGE_SIM_BUMP",        # (revisit.SIM_BUMP: in the code id, and an older generation's blocks must still be found)
    "BNGE_BLOCK_NOTE_LOG",
    "BNGE_BLOCK_VERIFY",    # (VERIFY: a block kept under its key is built again and compared; the same bytes kept)
    "BNGE_NAV_STATS",       # (navgraph.STATS: log lines)
    "BNGE_STATION_REACH",    # (stationreach: only the station groups in a tile's reach laid out, the same stations)
    "BNGE_SIGN_BOXES",    # (exitsigns: signs near decks and tiles found by boxes first, the same signs)
    "BNGE_TUNNEL_LINES",    # (groundlines: a tunnel chain's ground roads packed once, the same lines read)
    "BNGE_DECK_GEOM",    # (deckgeom: a bridge chain's pair tests by boxes, a cell's tagged outlines found once, the same decks)
    "BNGE_NATIVE_MATHS",    # (nativemaths: small numpy loops of the chains and plans in Rust, the same bits)
    "BNGE_TAG_ROWS",    # (tagrows: fence, barrier, shelter and public road rows of a map cell found once per layer, the same rows)
    "BNGE_RAMPS_NEAR",    # (rampmerges.reaches: no ramp layouts for a road tile no highway or link reaches, the same tile)
    "BNGE_PROPS_NEAR",    # (tagrows.near: a road tile lays out its props from the map features near it, the same props)
    "BNGE_SIGNAL_SPOTS",    # (furniture.SPOTS_ON: junction signal spots with less repeated work, the same spots)
    "BNGE_BOARD_EDGES",    # (travelboards: state line edges cut to the cell once, a path arc kept, the same boards)
    "BNGE_END_PAIRS",    # (grading: a bridge's lifts made once for both its ends, the same lifts)
    "BNGE_LIMIT_BOXES",    # (roads: a crossing asks the height limits near it only, the same limit)
    "BNGE_JOB_CAPTURE",     # (jobcapture.py: the jobs' arguments written beside the run)
    "BNGE_RAIL_BRIDGE_MEMO",     # (railways: level_bridge's answers kept, the same answers)
    "BNGE_RAIL_SHORT_JOB",     # (railprofile: a short window made once per build; that build stays short)
    "BNGE_VEG_ONCE",     # (vegetation: which process builds a tree cell, the same cells)
    "BNGE_GROUND_LAYER_MEMO",     # (genground: what a map layer's polygons and lines draw kept on it, the same ground)
    "BNGE_FAST_KERNELS",     # (the kernels' faster forms: the same bytes)
    "BNGE_FAST_PNG",     # (a block's PNGs through a quicker encoder: the same pixels)
    "BNGE_LOTS_AT_ONCE",     # (a layer's lots and photo rings worked out once: the same rings)
    "BNGE_FAR_SQ_ONCE",     # (genground: which far process renders a ground square, the same pixels)
    "BNGE_GORES_NEAR",     # (markings: which carriageways a ramp is measured against, the same gores)
    "BNGE_SHARED_LAYERS",   # (roadlayercache: finished roads layers mapped from one file, the same layers)
    "BNGE_SHARED_DEM",      # (demstore: decoded elevation tiles mapped from one file, the same values)
    "BNGE_PHOTO_FETCH_RAW",    # (imagery: photo tiles fetched ahead are not unpacked until a render reads them, the same tiles)
    "BNGE_STREET_BOXES",    # (geocode: a layer's street boxes kept, the nearest street measured against the near ones, the same street)
    "BNGE_VEG_HALVES",    # (vegetation: a road layer's half widths and margins worked out once, the same cells)
    "BNGE_SNOW_GROUND",    # (snowfield: a cell's snow ground made and kept with less work, the same values)
    "BNGE_SHADE_GRID",    # (genground: the shade step reads the texel grid the step before it made, the same photo)
    "BNGE_CHAIN_SHARE",    # (chainshare: a chain solved by one process of the run read by the others, the same chain)
    "BNGE_LEAN_SETS",    # (grading: merged plan sets held small and read near the asked points only, the same heights)
    "BNGE_BUS_ITEMS_KEPT",    # (busstations: the rows bus and railway station layouts read are kept for the last n map layers only, made again otherwise: the same rows)
    "BNGE_HALVES_KEPT",    # (groundlines: a tunnel chain's ground road widths gathered once per chain, the same floors)
    "BNGE_PLAN_LEAVE",    # (grading._leave: a cell planned for a place a teleport left is given up between two of its roads, finished plans the same)
    "BNGE_QUICK_CLEAR",    # (bldclear.rs: a footprint's samples measured once against the roads, the same outlines)
    "BNGE_POINT_CELLS",    # (pointcells: the map cells, planning region and decks many points lie near found in one Rust pass, the same answers)
    "BNGE_DECK_SHARE",    # (deckshare: a cell's corrected decks made by one process of the run read by the others, the same decks)
    "BNGE_ROADS_AHEAD",     # (earthd: when the AI road graph and the signs start, never what they make)
    "BNGE_PIN_HOLD_DAYS",   # (pagesdata: when a newer weekly build is taken; the builds a run uses are in the keys)
    "BNGE_SKIN_KEY_SHOWN",  # (blockworker: when a road skin is found again; its key names what it shows)
    "BNGE_JOB_CPU",         # (blockworker: log lines)
    "BNGE_KEY_WHY",         # (keywhy.py: a log line and a note of its own beside the caches)
    "BNGE_STALE_ANY_SWITCHES",
    # (tq384 stage 0's opt-in job trace and its run id: records only, jobtrace.py; through BNGE_SERVER_ENV too, env_key)
    "BNGE_JOBTRACE", "BNGE_JOBTRACE_RUN",
    # (tq408's opt-in short-retry climb, roads.SHORT_CLIMB: when a short road tile is built again, never what; through
    # BNGE_SERVER_ENV too, env_key)
    "BNGE_SHORT_CLIMB",
    # (tq334's session answer ledger, demledger.ENV: "port:secret", new each start and only with a token, whose keys
    # are per start already; which process answers a read, never what is kept, and the secret stays out of keys and
    # note names)
    "BNGE_DEM_LEDGER_KEY",
    # (tq557 D3 S10: the decision archive's counters as a log line at exit; records only)
    "BNGE_DEC_STATS",
})
# Keyed except at the value that keys as unset: (name, that value). BNGE_DEC_NS (tq557 D3 S7, revisit.NS_ENV) is earthd's
# revisit namespace for its workers, set in every run: "off" (an archive-off run on a cache that never had the archive
# on) is the keys of before D3, so it keys as unset and every archive-off player's block keys and place notes stay
# db446ba51's; "dec:N" (archive on; BNGE_DECISIONS=on keys it too, this also follows a DEC_EPOCH) and "decseen:N"
# (archive off on a cache that had it on, whose blocks of before D3 may stand on archive answers) keep keys of their
# own, as the revisit keys do
_ENV_UNSET_AT = {"BNGE_DEC_NS": "off"}
# Scheduling-only names keyed as unset inside BNGE_SERVER_ENV as well (the launcher's server-only variables)
_SERVER_ENV_ROUTE = frozenset({"BNGE_SHORT_CLIMB", "BNGE_MAPDATA_MB",
                                # (xproc: where lock files go, never what is made; earthd sets the last two itself)
                                "BNGE_LOCKS_LOCAL", "BNGE_XPROC_LOCAL", "BNGE_XPROC_ROOT"})

_code = []
_lock = threading.Lock()


def _code_id():
    """revisit.code_key with earthd.py's own bytes (its copy of the build: a teleport's first block), once a process.
    A packaged app without the source: its build's fingerprints (CODE_ID, REVISIT_ID) and VERSION instead."""
    with _lock:
        if not _code:
            here = os.path.dirname(os.path.abspath(__file__))
            h = hashlib.sha256(revisit.code_key().encode())
            found = False
            for p in (os.path.join(here, "earthd.py"),):
                try:
                    with open(p, "rb") as f:
                        h.update(b"earthd\0" + f.read())
                    found = True
                except OSError:
                    pass
            if not found:
                for p in (os.path.join(here, "CODE_ID"), os.path.join(here, "REVISIT_ID"),
                          os.path.join(os.path.dirname(here), "VERSION"), os.path.join(here, "VERSION")):
                    try:
                        with open(p, "rb") as f:
                            h.update(os.path.basename(p).encode() + b"\0" + f.read())
                    except OSError:
                        pass
            _code.append(h.hexdigest())
        return _code[0]


def warm():
    """The code id made on a thread now (a block process's start): the first block's key does not wait for it."""
    threading.Thread(target=_code_id, daemon=True, name="block-cache-code").start()


# BNGE_BLOCK_KEY_STABLE=1 (fork experiment, off): two values new at every server start are not keyed as they are, so
# that a block kept in one run is found in the next (docs/research/server-ram-05-block-keys.md):
# - BNGE_GPU_OWNER, the main process's pid (fast.gpu_owner): left out. The GPU kernels make texture blocks (bc1, bc7)
#   and the photos' seams (colormatch); none makes a height, a material index or a hole, which is all a file here holds.
#   BNGE_GPU and the rest of the GPU's settings stay keyed.
# - BNGE_PAGES_SESSION, the run's folder of decided manifests: keyed by the builds decided in it (pagesdata.
#   session_builds: every dataset but PAGES_UNREAD). A dataset first decided during a build changes the key between its
#   begin and its finish: not kept, so a kept block's key names every build it can have read. A folder that cannot say
#   is keyed by its path, as without the switch.
# The switch is itself in the key (not in _ENV_IGNORED): blocks and place notes kept with it on and off never meet.
KEY_STABLE = "BNGE_BLOCK_KEY_STABLE"
_PER_START = ("BNGE_GPU_OWNER", "BNGE_PAGES_SESSION")
# Datasets no block reads, decided when something else first asks (minutes into a run, or never): in the key they made
# a run's first blocks other ones than the last run's. tests/test_block_key_stable.py holds their readers to this list.
PAGES_UNREAD = {
    "snowpack": "the snow's state (snowfield, roadstate): photos and road skins. A block's snow slot is chosen as its "
                ".ter is written, on a hit too (surface.write_ter)",
    "winterpacks:leaftype": "the snow's and the season's photos (snowcover)",
    "winterpacks:watershare": "the snow's photos (snowcover)",
    "powerplants:powerplants": "the power plants' stream, the map and the buildings",
    "nbiskew:nbiskew": "in MapData.versions() whenever a road rule reads it",
    "nycmassing": "New York's buildings", "nyctanks": "New York's roof tanks",
}


# BNGE_BLOCK_PADS_PAINTED=1 (fork experiment, off by default): a block's pads are keyed by what they can paint in it
# (surface.Surface.pad_digest_painted). Without it the key holds every pad within PAD_MARGIN_M of the block, in the order
# the road tiles handed them in, which differs from run to run: 9 of 12 blocks a warm run built again differed from the
# kept ones in that part alone (2026-12-24). In the key itself, as every BNGE_* output switch.
PADS_PAINTED = "BNGE_BLOCK_PADS_PAINTED"


def pads_painted():
    return os.environ.get(PADS_PAINTED, "").strip().lower() in ("1", "on", "true", "yes")


def key_stable():
    return os.environ.get(KEY_STABLE, "").strip().lower() in ("1", "on", "true", "yes")


def pages_unread(name):
    """Is dataset name (its session ident before the "|") one no terrain block reads (PAGES_UNREAD, the roofs' lod2*)?"""
    name = name.split("/", 1)[0]
    return name in PAGES_UNREAD or name == "lod2" or name.startswith("lod2-")


def _per_start(note):
    """What stands in the key for _PER_START's values (KEY_STABLE on); note: for a place's "latest" note, which leaves
    the data's builds out as it does the map data's versions."""
    if note:
        return ()
    raw = os.environ.get("BNGE_PAGES_SESSION")
    if raw is None:
        return ()
    import pagesdata
    builds = pagesdata.session_builds(pages_unread)
    return (("pages", raw if builds is None else builds),)


def env_key(note=False):
    # (BNGE_SERVER_ENV keys as its whitespace-split items without the job trace's, joined by one space, empty as unset:
    # tracing on through the launcher's server-only variables keys as off, jobtrace.strip_server_env. Codex r366 P1 #2,
    # r384 P1 #1)
    import jobtrace
    stable = key_stable()
    out = list(_per_start(note)) if stable else []
    for k, v in os.environ.items():
        if k.startswith("BNGE_") and k not in _ENV_IGNORED:
            if stable and k in _PER_START:
                continue
            if k in _ENV_UNSET_AT and v.strip() == _ENV_UNSET_AT[k]:    # (revisit._ns_parse's reading of "off")
                continue
            if k == "BNGE_SERVER_ENV":
                v = jobtrace.strip_server_env(v)
                if v is not None:
                    v = " ".join(t for t in v.split() if t.partition("=")[0].upper() not in _SERVER_ENV_ROUTE) or None
                if v is None:
                    continue
            out.append((k, v))
    return tuple(sorted(out))


def settings(grading, md, widths, surface, sea, airports, lids):
    """The settings that change a block, as the key holds them (the caller's state: blockworker._State or earthd.Server)."""
    import grading as gradingmod
    import roads as roadsmod
    db = getattr(airports, "db", None)
    return (bool(grading), md is not None, widths is not None, surface is not None, sea is not None,
            None if airports is None else str(getattr(db, "snapshot", "?")), lids is not None,
            repr(getattr(roadsmod, "ROADS_IN_GROUND", None)), float(gradingmod.ROAD_LIFT),
            None if surface is None else (bool(getattr(surface, "gas_pads", False)),
                                          bool(getattr(surface, "bus_pads", False)),
                                          getattr(surface, "extra_pads", None) is not None))


def ground_rules(grading, md, widths, surface, sea, airports, lids):
    """The GROUND RULES fingerprint: every server setting that changes the ground or the road geometry built on it
    (--grading, the map data, --road-widths, --surface, --sea, --airports and its snapshot, the tunnel lids, roads in
    the ground, the road lift): settings() without the surface's pad switches, which come on with a session's first
    pads. ONE fingerprint for everything that stands on that ground: the terrain blocks' keys (settings), the road
    geotiles' content and skins, the trees, the sign tiles, the block photos (blockworker._ground_rules, earthd
    Server.ground_rules). None of these is a BNE_* switch, so the revisit code key does not hold them: a skin kept
    with --grading on was a hit with it off, on terrain that had changed (review of 2026-11-13)."""
    return settings(grading, md, widths, surface, sea, airports, lids)[:9]


def _versions(md):
    if md is None or not hasattr(md, "versions"):
        return None
    try:
        return json.dumps(md.versions(), sort_keys=True, default=repr)
    except Exception as e:      # (no versions: no key, nothing read or kept)
        log.debug("block cache: map data versions: %s: %s", type(e).__name__, e)
        raise


def _h(*parts):
    return hashlib.sha256(repr(parts).encode()).digest()


class _Writer:
    """This process's writes (in the build's thread, after its files: ~10-25 ms for a whole block's 64 chunks on 8
    threads, ~3 ms for a moved block's 8; a thread of their own raced the test folders' removal and held the heights
    in memory) and its prunes (on a thread of their own, one at a time)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.written = 0            # bytes since the last prune
        self.pruning = False
        self.stats = {"chunksWritten": 0, "blocksWritten": 0, "bytesWritten": 0}

    def write(self, cache_dir, chunk_keys, u, block):
        d = folder(cache_dir)
        if not os.path.isdir(cache_dir):       # (the cache folder removed under us: nothing made again)
            return False
        n = files = 0
        if chunk_keys:
            files, n = fast._ef.blockstore_put_heights(d, chunk_keys, u, HEIGHTS_LEVEL)
        b = 0
        if block is not None:
            key, size, idx, holes, meta = block
            b = fast._ef.blockstore_put_block(d, key, size, idx, holes, meta, BLOCK_LEVEL)
        lim = max_mb() * 1e6
        with self.lock:
            self.stats["chunksWritten"] += files
            self.stats["blocksWritten"] += int(b > 0)
            self.stats["bytesWritten"] += n + b
            self.written += n + b
            prune_now = self.written > lim / 10 and not self.pruning
            if prune_now:
                self.written, self.pruning = 0, True
        if prune_now:
            threading.Thread(target=self._prune, args=(d, lim), daemon=True, name="block-cache-prune").start()
        return True

    def _prune(self, d, lim):
        try:
            removed, left = fast._ef.blockstore_prune(d, int(lim), LOW_WATER, KEEP_S)
            if removed:
                log.info("block cache: %d files removed, %.2f GB left", removed, left / 1e9)
        except Exception as e:
            log.warning("block cache: not cut back: %s: %s", type(e).__name__, e)
        finally:
            self.pruning = False


_writer = _Writer()


# BNGE_BLOCK_VERIFY=1 (diagnostic, off): nothing kept is used. A block or chunk that would have come from the disk is
# built anyway and compared with the kept one bit by bit, one INFO line a block ("blockverify ...: identical" or
# "DIFFERENT"). As slow as no cache.
VERIFY = os.environ.get("BNGE_BLOCK_VERIFY", "").strip().lower() in ("1", "on", "true", "yes")


class ChunkDisk:
    """heightmap.grid_u_chunked's view of the disk for one block: load(chunk ids) -> {id: (CHUNK, CHUNK) heights} of
    those on disk; computed: [(id, heights)] the build made (kept by Build.finish when the block is complete)."""

    def __init__(self, build):
        self.build = build
        self.computed = []
        self.read = 0
        self.kept = {}              # (VERIFY) chunk id -> its heights on the disk, not given to the build

    def load(self, ks):
        keys = [self.build.chunk_keys[k] for k in ks]
        if not keys:
            return {}
        u, found = fast._ef.blockstore_get_heights(self.build.dir, keys, heightmap.CHUNK)
        if VERIFY:
            self.kept.update((k, u[i]) for i, k in enumerate(ks) if found[i])
            return {}
        self.read += sum(found)
        return {k: u[i] for i, k in enumerate(ks) if found[i]}


class _AltDisk:
    """ChunkDisk's load for an older generation's chunk keys (Build.stale_hit)."""

    def __init__(self, d, chunk_keys):
        self.dir, self.chunk_keys = d, chunk_keys

    def load(self, ks):
        keys = [self.chunk_keys[k] for k in ks]
        if not keys:
            return {}
        u, found = fast._ef.blockstore_get_heights(self.dir, keys, heightmap.CHUNK)
        return {k: u[i] for i, k in enumerate(ks) if found[i]}


class Build:
    """One graded block's cache handle: begin() makes it before the block is built."""

    def __init__(self, cache_dir, frame, hm_zoom, cx, cy, size, q, setting, md, surface, chunks, seat=None, probe=False):
        self.cache_dir, self.dir = cache_dir, folder(cache_dir)
        self.frame, self.hm_zoom, self.cx, self.cy, self.size, self.q = frame, hm_zoom, cx, cy, size, q
        self.seat, self.probe = seat, probe
        self.setting, self.md, self.surface, self.chunks = setting, md, surface, chunks
        self.cells = heightmap.block_chunks(cx, cy, size)
        self.scope = revisit.begin()        # (this block's own faults: revisit.scope; ended by finish)
        self.base, self.pads = self._keys()
        self.block_key0 = self.block_key.hex()      # (as begun: _short makes the keys again)
        self.disk = ChunkDisk(self)
        self.hit_info = None
        self.kept_block = None              # (VERIFY) what hit() would have given

    def _keys(self):
        """(base key, (chunk pad digests, block pad digest)); sets chunk_keys and block_key."""
        f = self.frame
        parts = {"format": FORMAT, "code": _code_id(), "plans": _plans_format(), "versions": _versions(self.md),
                 "settings": self.setting, "env": env_key(),
                 "frame": (repr(float(f.lat0)), repr(float(f.lon0)), repr(float(getattr(f, "h0", 0.0)))),
                 "dem": int(self.hm_zoom), "lattice": (float(heightmap.SQUARE), int(heightmap.CHUNK)),
                 # (tq557 iso-F: a block holds plan output (graded ground, holes) a release before may have made from
                 # the decision archive's answers; its chunks and the place's note too: none of them read again)
                 "iso": revisit.ISO_EPOCH}
        if hasattr(self, "parts"):      # (the end of a build: what changed, for the log)
            self.why = [n if n != "env" else f"env {sorted(set(self.parts[n]) ^ set(v))}"
                        for n, v in parts.items() if self.parts.get(n) != v]
        self.parts = parts
        base = _h("bnge-block", *sorted(parts.items()))
        s = heightmap.SQUARE
        ks = [k for _, _, k in self.cells]
        x0 = np.array([kx * heightmap.CHUNK * s for kx, _ in ks], np.float64)
        y0 = np.array([ky * heightmap.CHUNK * s for _, ky in ks], np.float64)
        w = heightmap.CHUNK * s
        boxes = self._boxes(np.concatenate([x0, [self.cx - self.size * s / 2]]),
                            np.concatenate([y0, [self.cy - self.size * s / 2]]),
                            np.concatenate([np.full(len(ks), w), [self.size * s]]))
        surf = self.surface
        import roadsurf     # (the photo's road surface verdicts this run uses round each: the plans' and paint's)
        tags = [roadsurf.area_tags(b[0], b[2], b[1], b[3]) for b in boxes]
        cpads = [(surf.pad_digest(*b, bus_only=True) if surf is not None else b"", tags[i])
                 for i, b in enumerate(boxes[:-1])]
        if surf is None:
            bpad = b""
        elif pads_painted():
            bpad = surf.pad_digest_painted(f, self.cx - self.size * s / 2, self.cy - self.size * s / 2, self.size * s)
        else:
            bpad = surf.pad_digest(*boxes[-1])
        bpad = (bpad, tags[-1])
        self.chunk_keys = {k: _h(base, "heights", int(k[0]), int(k[1]), cpads[i]) for i, k in enumerate(ks)}
        seat_key = () if self.seat is None else (self.seat.key,)
        self.block_key = _h(base, *seat_key, "block", repr(float(self.cx)), repr(float(self.cy)), int(self.size), repr(float(self.q)),
                            bpad, tuple(self.chunk_keys[k] for k in ks))
        return base, (tuple(cpads), bpad)

    def _boxes(self, x0, y0, w):
        """(lat0, lat1, lon0, lon1) of each square (x0, y0, side w) of the anchor frame, PAD_MARGIN_M wider (more than the
        grading's reach, grading.T_MAX + 40 m)."""
        m = PAD_MARGIN_M
        xs = np.stack([x0 - m, x0 + w + m, x0 - m, x0 + w + m], 1)
        ys = np.stack([y0 - m, y0 - m, y0 + w + m, y0 + w + m], 1)
        la, lo, _ = self.frame.enu_to_geodetic(xs.ravel(), ys.ravel(), np.zeros(xs.size))
        la, lo = np.asarray(la, np.float64).reshape(xs.shape), np.asarray(lo, np.float64).reshape(xs.shape)
        return [(float(a.min()), float(a.max()), float(b.min()), float(b.max())) for a, b in zip(la, lo)]

    # ---- a hit ----

    def hit(self, out_dir, name, ter_name, ground_at, with_surface):
        """The block written from the cache (heightmap PNG name, masks, .ter ter_name in out_dir) when its entry and
        every chunk are there: its info (as the build's, without stages), or None (build it). In a revisit.stale
        scope a miss falls back to an older generation's block (stale_hit: its info has "stale", the generation's
        id); with only the older generation alone is read and a miss raises revisit.StaleMiss."""
        if VERIFY and not revisit.stale_only():
            self.kept_block = self._read(self.block_key, None, _AltDisk(self.dir, self.chunk_keys), with_surface)
            return None
        got = None if revisit.stale_only() else self._read(self.block_key, self.chunks, self.disk, with_surface)
        gid = None
        if got is None:
            for gen in revisit.stale_gens():
                got = self.stale_hit(gen, with_surface)
                if got is not None:
                    gid = gen["id"]
                    break
            if got is None:
                if revisit.stale_only():
                    revisit.end(self.scope)
                    raise revisit.StaleMiss("block")
                if keywhy.ON:
                    keywhy.miss(self.cache_dir, "block", self._label(), self._place(), self.block_key.hex(),
                                self._why_parts())
                return None
        if keywhy.ON:
            keywhy.hit("block", self._label() + ("" if gid is None else f" (generation {gid})"))
        info = self._write(got, out_dir, name, ter_name, ground_at)
        if gid is not None:
            info["stale"] = gid
            revisit.note_stale_hit(gid)
        self.hit_info = info
        return info

    # ---- keywhy.py's view of the key (BNGE_KEY_WHY) ----

    def _label(self):
        return f"{self.cx:g},{self.cy:g}"

    def _place(self):
        return self.parts["frame"], float(self.cx), float(self.cy), int(self.size), float(self.q)

    def _why_parts(self):
        """The key's parts by name (_keys)."""
        p = dict(self.parts, env=keywhy.env_parts(self.parts["env"]))
        p["versions"] = json.loads(p["versions"]) if p["versions"] else None
        p["settings"] = {str(i): v for i, v in enumerate(self.setting)} if isinstance(self.setting, tuple) else self.setting
        cpads, bpad = self.pads
        p["pads"] = {"block": bpad[0], "chunks": tuple(c[0] for c in cpads)}
        p["tags"] = {"block": bpad[1], "chunks": tuple(c[1] for c in cpads)}
        p["seat"] = None if self.seat is None else self.seat.key
        return p

    def _latest_path(self):
        """The file of this block place's "latest" note: keyed by every part of the block's key but the generation's
        (the code, the plans' format) and the pads."""
        # (nor the map data's versions: a run learns its shards' releases as it reads them, the first block's key is
        # made before; a block of other map data is still the place's last version, and the road tiles, keyed by the
        # versions, then miss and end the stale mode)
        parts = {n: v for n, v in self.parts.items() if n not in ("code", "plans", "versions")}
        # (the surface's pad switches come on with a session's first pads, as the pads do: not the place's either)
        if key_stable():
            parts["env"] = env_key(note=True)
        parts["settings"] = tuple(self.setting)[:9] if isinstance(self.setting, tuple) else self.setting
        # This is a location index. A probe can read the note without building any tops.
        # Its full seat signature is checked in stale_hit before the recorded block is served.
        import deckseat
        seat_format = (("deckseat", deckseat.FORMAT),) if self.seat is not None or (
            self.probe and self.md is not None and deckseat.active()) else ()
        h = _h("bnge-block-latest", *seat_format, *sorted(parts.items()), repr(float(self.cx)), repr(float(self.cy)), int(self.size),
               repr(float(self.q))).hex()
        if os.environ.get("BNGE_BLOCK_NOTE_LOG"):       # (debugging: what a place's note is keyed by)
            log.info("block note %s: %r", h[:12], (sorted(parts.items()), self.cx, self.cy, self.size, self.q))
        return os.path.join(self.dir, h[:2], h + LATEST_EXT)

    def note_latest(self):
        """This block (just kept) is the last one kept at its place: its generation and keys in the place's note."""
        ks = [k for _, _, k in self.cells]
        rec = {"code": self.parts["code"], "plans": self.parts["plans"], "block": self.block_key.hex(),
               "chunks": [self.chunk_keys[k].hex() for k in ks]}
        if self.seat is not None:
            rec["seat"] = self.seat.key
        path = self._latest_path()
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f)
            os.replace(tmp, path)
        except OSError:
            pass

    def latest(self):
        """The place's note ({"code", "plans", "block", "chunks"}), or None."""
        try:
            with open(self._latest_path(), encoding="utf-8") as f:
                rec = json.load(f)
            ks = [k for _, _, k in self.cells]
            if not (isinstance(rec["code"], str) and isinstance(rec["plans"], str) and len(rec["chunks"]) == len(ks)):
                return None
            bytes.fromhex(rec["block"])
            return rec
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def latest_is_current(self):
        """Is the last block kept at this place this generation's (whatever its pads)?"""
        rec = self.latest()
        return rec is not None and rec["code"] == self.parts["code"] and rec["plans"] == self.parts["plans"]

    def stale_hit(self, gen, with_surface=True):
        """(idx, holes, meta, heights) of the last block kept at this place when it is generation gen's, or None: none
        kept, another generation's, its entry or one of its chunks gone, or this code cannot read that generation's
        blocks. Nothing goes into the anchor's chunk memory."""
        if not revisit.readable(gen, "block"):
            return None
        rec = self.latest()
        if rec is None or rec["code"] != gen["block"] or rec["plans"] != gen["plans"]:
            return None
        if not self.probe and rec.get("seat") != (list(self.seat.key) if self.seat is not None else None):
            return None
        try:
            ks = [k for _, _, k in self.cells]
            chunk_keys = {k: bytes.fromhex(h) for k, h in zip(ks, rec["chunks"])}
            got = self._read(bytes.fromhex(rec["block"]), None, _AltDisk(self.dir, chunk_keys), with_surface)
        except (ValueError, TypeError):
            return None
        if got is not None:
            try:
                os.utime(self._latest_path(), None)     # (used: prune_latest)
            except OSError:
                pass
        return got

    def _read(self, block_key, chunks, disk, with_surface):
        got = fast._ef.blockstore_get_block(self.dir, block_key, int(self.size))
        if got is None:
            return None
        idx, holes, meta = got
        meta = json.loads(bytes(meta).decode("utf-8"))
        if bool(meta.get("surface")) != bool(with_surface):
            return None
        u = heightmap.chunk_grid(self.cx, self.cy, self.size, chunks, disk)
        if u is None:
            return None
        if self.seat is not None:
            # Disk and memory chunks hold the pre-seat grid, just as on a cold build.
            u = self.seat.apply_grid(u.copy(), heightmap.lattice_index(self.cx, self.size),
                                     heightmap.lattice_index(self.cy, self.size), self.seat.box)
        return idx, holes, meta, u

    def _write(self, got, out_dir, name, ter_name, ground_at):
        idx, holes, meta, u = got
        import surface as surfacemod
        q, z_base, max_height, qgrid = heightmap.write_png(os.path.join(out_dir, name), u, self.q)
        gz = heightmap.height_at(qgrid, z_base, max_height, self.cx, self.cy, *ground_at) if ground_at else None
        info = {"heightmap": name, "cx": self.cx, "cy": self.cy, "zBase": z_base, "maxHeight": max_height, "q": q,
                "groundZ": None if gz is None else round(gz, 3), "minU": float(u.min()), "maxU": float(u.max())}
        if idx is not None and meta.get("surface"):
            info["layers"] = surfacemod.write_masks(idx[::-1], out_dir, name[:-4])
            info["surfaceComplete"] = meta["surfaceComplete"]
            info["roadsComplete"] = meta["roadsComplete"]
        ter = idx
        if holes is not None:
            ter = np.zeros(holes.shape, np.uint8) if idx is None else idx.copy()
            ter[holes] = heightmap.TER_HOLE
            info["tunnelHoles"] = int(holes.sum())
        info["ter"], mats = surfacemod.write_ter(out_dir, ter_name, qgrid, ter)
        if mats is not None:
            info["mats"] = mats
        return info

    # ---- a build ----

    def finish(self, info, keep, idx_pre, idx_ter, g):
        """After the block was built and written: its chunks and entry written to the disk when the build was complete,
        else its new chunks marked dirty in the memory. idx_pre: the material index before the tunnel holes (None: no
        surface); idx_ter: the .ter's (holes in; None: none). Returns whether it was kept."""
        revisit.end(self.scope)
        computed = self.disk.computed
        ks = [k for _, _, k in self.cells]
        parts = self._why_parts() if keywhy.ON else None        # (_short makes self.parts again)
        why = self._short(info, keep, g, ks)
        if parts is not None:
            keywhy.built(self.cache_dir, "block", self._place(), self.block_key0, parts, why is None, why)
        holes = None
        if idx_ter is not None:
            h = idx_ter == heightmap.TER_HOLE
            if idx_pre is not None:
                h &= idx_pre != heightmap.TER_HOLE
            holes = h if h.any() else None
        if VERIFY:
            self._verify(idx_pre, holes, why)
        if why is not None:
            if computed and self.chunks is not None:
                self.chunks.mark_dirty([k for k, _ in computed])
            log.debug("block cache: block (%s, %s) not kept: %s", self.cx, self.cy, why)
            return False
        meta = {"surface": idx_pre is not None, "surfaceComplete": info.get("surfaceComplete"),
                "roadsComplete": info.get("roadsComplete")}
        block = (self.block_key, int(self.size),
                 None if idx_pre is None else np.ascontiguousarray(idx_pre, np.uint8),
                 None if holes is None else np.ascontiguousarray(holes), json.dumps(meta, sort_keys=True).encode())
        keys = [self.chunk_keys[k] for k, _ in computed]
        u = (np.ascontiguousarray(np.stack([c for _, c in computed]), np.float64) if computed
             else np.zeros((0, heightmap.CHUNK, heightmap.CHUNK)))
        kept = _writer.write(self.cache_dir, keys, u, block)
        if kept:
            self.note_latest()
        return kept

    def _verify(self, idx, holes, why):
        """VERIFY: this build against what the disk had under its keys, logged. why: finish's (None: complete)."""
        diff, n = [], 0
        for k, u in self.disk.computed:
            was = self.disk.kept.get(k)
            if was is None:
                continue
            n += 1
            if np.asarray(u, np.float64).tobytes() != np.asarray(was, np.float64).tobytes():
                diff.append(f"chunk {k} up to {float(np.max(np.abs(np.asarray(u) - was))):.4g} m")
        if self.kept_block is not None:
            for name, new, old in (("index", idx, self.kept_block[0]), ("holes", holes, self.kept_block[1])):
                if (new is None) != (old is None):
                    diff.append(f"{name}: one has none")
                elif new is not None and not np.array_equal(new, old):
                    diff.append(f"{name}: {int((np.asarray(new) != np.asarray(old)).sum())} samples")
        elif not n:
            return
        log.info("blockverify %s: %s (%s, %d of %d chunks built were kept)%s", self._label(),
                 "identical" if not diff else f"DIFFERENT: {'; '.join(diff[:6])}{' ...' if len(diff) > 6 else ''}",
                 "whole block kept" if self.kept_block is not None else "chunks alone", n, len(self.disk.computed),
                 "" if why is None else f"; this build was short: {why}")

    def _short(self, info, keep, g, ks):
        """Why the build may not be kept (None: it may)."""
        if self.seat is not None and not getattr(self.seat, "cacheable", True):
            return "seat build overlapped an unavailable input"
        if not self.scope.complete:
            return "something it read failed or was missing" + (f" ({self.scope.why_not()})" if revisit.SITES else "")
        if info.get("surfaceComplete") is False or info.get("roadsComplete") is False:
            return "surface incomplete"
        if self.chunks is not None and self.chunks.any_dirty(ks):
            return "chunks of a short build in it"
        if g is not None:
            import grading as gradingmod
            lat, lon = keep.get("lat"), keep.get("lon")
            if lat is None:
                return "no positions"
            la = np.array([np.min(lat), np.max(lat)])
            lo = np.array([np.min(lon), np.max(lon)])
            if not gradingmod.plans_complete(g._keys(la, lo)):
                return "plans short or not known complete"
        try:
            if self._keys() != (self.base, self.pads):
                return f"its inputs changed during the build ({', '.join(self.why) or 'the pads'})"
        except Exception as e:
            return f"keys: {type(e).__name__}"
        return None


def _plans_format():
    import plancache
    return plancache.plans_format()


def begin(cache_dir, frame, hm_zoom, cx, cy, size, q, setting, md, surface, chunks, seat=None, probe=False):
    """A Build for a graded block (cx, cy) of the anchor frame, or None (the cache off, the block off the chunk grid, no
    native kernels, its keys not to be had)."""
    if not _on() or cache_dir is None or chunks is None or heightmap.block_chunks(cx, cy, size) is None:
        return None
    try:
        fast.require(NATIVE, "terrain block cache")
        return Build(cache_dir, frame, hm_zoom, cx, cy, size, q, setting, md, surface, chunks, seat, probe)
    except Exception as e:
        log.debug("block cache: block (%s, %s) uncached: %s: %s", cx, cy, type(e).__name__, e)
        return None


def stats():
    with _writer.lock:
        return dict(_writer.stats)
