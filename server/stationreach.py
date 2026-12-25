"""BNGE_STATION_REACH=1 (fork experiment, off): a road tile lays out only the station groups that can reach it.

railstations.stations_near and busstations.stations_near read whole map cells, lay out every station group in them in
the tile's own frame, and then drop the stations too far from the tile. In downtown Chicago 275 of 308 railway groups and
114 of 114 bus groups were laid out for nothing (50 tiles). Here each group's reach is worked out once a process, in the
group's own frame: boxes round everything its stations' geometry can come from. A group whose boxes are out of the
tile's reach is not laid out.

The same stations come out, in the same order:
- The boxes hold every item the layout can take, by the layout's own distances with room to spare (rail_assemble,
  bus_assemble), so a group left out had only stations the reach test drops.
- The reach test also drops a station already seen in an earlier group (the same hub: the same seeds). So a group whose
  hubs in reach were all found before is left out too. The other way round, a station out of reach in an earlier group
  hides the same one in a later group: when a group laid out has a station of a group left out, the tile is done again
  the old way (Pick.add).
- Two frames give the same distances to a few millimetres. A group where a distance that decides what a station is lies
  within TIE_M of its limit is never left out.
A group that cannot be read is laid out as before (the old path's error handling)."""
import hashlib
import os
import threading
from collections import OrderedDict

import numpy as np

import busstations as bs
import dnp

ON = os.environ.get("BNGE_STATION_REACH", "").strip().lower() in ("1", "on", "true", "yes")
KEPT = 512              # groups' reaches kept (some 200 bytes each)
TIE_M = 0.5
ROOM_M = 10.0           # m round a box: its corners' way through another frame, the vertices snapped to a track

RAIL_LINK_M = 450.0     # layout.rs rail_find: seeds this near are one station
RAIL_PLATFORM_M = 380.0  # ... mapped: a platform's centre this near the hub
RAIL_SYNTH_M = 220.0    # ... rail_synth: 60 m to the track, 125 m along it, the platform's edge and width
BUS_LINK_M = 120.0      # busstation/layout.rs bus_find
BUS_BAY_M = 40.0        # ... assemble: a bay of the region this near the hub
BUS_MEMBER_M = 170.0    # ... assemble: the farthest limit on a building's or platform's centre from the hub is 150 m

_memo = OrderedDict()
_lock = threading.Lock()


class Reach:
    """What a group's stations can be: per hub its seeds' ids, its key (hub) and the boxes (corners' lat, lon; of: each box's
    hub) round all its geometry; never: always laid out."""
    __slots__ = ("ids", "hub", "la", "lo", "of", "never")

    def __init__(self, ids=(), hub=(), la=None, lo=None, of=None, never=False):
        self.ids, self.hub, self.la, self.lo, self.of, self.never = ids, hub, la, lo, of, never


def _made(frame, ids, hubs, boxes):
    """Reach of the hubs' boxes [[(4, 2)]] in frame."""
    if not ids:
        return Reach()
    of = np.array([k for k, bs_ in enumerate(boxes) for _ in bs_], np.int64)
    p = np.concatenate([b for bs_ in boxes for b in bs_])
    if not np.isfinite(p).all():
        return Reach(never=True)
    la, lo, _ = frame.enu_to_geodetic(p[:, 0], p[:, 1], np.zeros(len(p)))
    return Reach(tuple(ids), hubs, np.asarray(la, np.float64), np.asarray(lo, np.float64), of)


def _near_limit(d, limit):
    return bool(np.any(np.abs(d - limit) <= TIE_M))


def _tied(centres, limit):
    """Does a pair of centres lie within TIE_M of the distance that links them?"""
    c = np.asarray(centres, np.float64).reshape(-1, 2)
    return any(_near_limit(dnp.hypot(c[i + 1:, 0] - c[i, 0], c[i + 1:, 1] - c[i, 1]), limit) for i in range(len(c) - 1))


def _edge_tied(items, centre, radius):
    """Is a seed's nearest vertex within TIE_M of the search radius (read in one frame, not in another)?"""
    return any(_near_limit(dnp.hypot(it["xy"][:, 0] - centre[0], it["xy"][:, 1] - centre[1]).min(), radius)
               for it in items)


def _box(rings, room):
    p = np.concatenate([np.asarray(r, np.float64).reshape(-1, 2) for r in rings])
    lo, hi = p.min(0) - room, p.max(0) + room
    return np.array([[lo[0], lo[1]], [lo[0], hi[1]], [hi[0], lo[1]], [hi[0], hi[1]]], np.float64)


def _id(it):
    return str(it["id"])


def rail_reach(frame, items, centre, radius):
    """items: read TIE_M past radius round centre in the group's own frame (railstations._group's are at radius)."""
    import railstations as rs
    seeds = [it for it in items if it["layer"] == "infrastructure" and it["cls"] in ("railway_station", "railway_halt")
             and it["kind"] == "point" or it["layer"] == "buildings" and it["cls"] == "train_station"]
    if not seeds:
        return Reach()
    if _tied([bs.item_centroid(it) for it in seeds], RAIL_LINK_M) or _edge_tied(seeds, centre, radius):
        return Reach(never=True)
    groups = rs.find(items)
    hubs = [np.asarray(h, np.float64)[:2] for h in rs.hubs_of(groups)]
    plats = []
    for it in items:
        if rs.is_train_platform(it):
            width = 0.0 if it["kind"] == "polygon" else rs._num((it.get("tags") or {}).get("width")) or 4.0
            plats.append((bs.item_centroid(it), _box([it["xy"]], abs(width) + ROOM_M)))
    if not np.isfinite(hubs).all():
        return Reach(never=True)
    h = np.array(hubs)
    la, lo, _ = frame.enu_to_geodetic(h[:, 0], h[:, 1], np.zeros(len(h)))
    return _made(frame, [tuple(_id(it) for it in g) for g in groups], np.column_stack([la, lo]),
                 [[_box([h], RAIL_SYNTH_M + ROOM_M)] + [b for c, b in plats
                                                       if not dnp.hypot(*(c - h)) > RAIL_PLATFORM_M + ROOM_M] for h in hubs])


def bus_reach(frame, items, centre, radius):
    """rail_reach for busstations._group_stations' items."""
    seeds = [it for it in items if it["layer"] == "infrastructure" and it["cls"] == "bus_station" or
             it["layer"] == "buildings" and (it.get("tags") or {}).get("amenity") == "bus_station"]
    if not seeds:
        return Reach()
    places = [it for it in items if it["layer"] == "places" and it.get("taxonomy") == "bus_station"]
    cen = [bs.item_centroid(it) for it in seeds + places]
    if _tied(cen, BUS_LINK_M) or _edge_tied(seeds + places, centre, radius):
        return Reach(never=True)
    # (bus_find's clusters: seeds linked within BUS_LINK_M, and the places that near one of them)
    c = np.array(cen, np.float64).reshape(-1, 2)
    left, clusters = list(range(len(seeds))), []
    while left:
        got = [left.pop(0)]
        for i in got:
            near = [j for j in left if dnp.hypot(*(c[i] - c[j])) <= BUS_LINK_M]
            got += near
            left = [j for j in left if j not in near]
        clusters.append(got + [len(seeds) + k for k in range(len(places))
                               if any(dnp.hypot(*(c[len(seeds) + k] - c[i])) <= BUS_LINK_M for i in got)])
    all_ = seeds + places
    body = [(bs.item_centroid(it), it["xy"]) for it in items if it["layer"] in ("buildings", "infrastructure")]
    ids, fids, boxes = [], [], []
    for g in clusters:
        hull = _box([[cen[i] for i in g]] + [all_[i]["xy"] for i in g], ROOM_M)     # (the hub, and a boundary: a seed's ring)
        lo, hi = hull[0] - BUS_MEMBER_M, hull[3] + BUS_MEMBER_M
        ids.append(tuple(sorted(_id(all_[i]) for i in g)))
        fids.append(hashlib.blake2b("|".join(ids[-1]).encode(), digest_size=6).hexdigest())     # (Station.fid)
        boxes.append([_box([hull], BUS_BAY_M + ROOM_M)] + [_box([xy], 2 * ROOM_M) for q, xy in body
                                                           if not (np.any(q < lo) or np.any(q > hi))])
    # (a region is the hull of a cluster's boxes, not each box: one box round them)
    return _made(frame, ids, fids, [[_box(b, 0.0)] for b in boxes])


def reach_of(kind, md, group, items_of, make, radius):
    """Group's Reach, kept a process. items_of(frame, centre, radius): the layout's items."""
    key = (kind, id(md), group)
    with _lock:
        got = _memo.get(key)
        if got is not None:
            _memo.move_to_end(key)
            return got
    import revisit
    frame = bs.group_frame(group)
    e, n, _ = frame.geodetic_to_enu(np.array([g[1] for g in group]), np.array([g[0] for g in group]),
                                    np.zeros(len(group)))
    centre = (float(np.mean(e)), float(np.mean(n)))
    with revisit.scope() as read:
        try:
            got = make(frame, items_of(frame, centre, radius + 2 * TIE_M), centre, radius)
        except Exception:           # (unreadable: the old path says so, or reads it by then)
            return Reach(never=True)
    if read.n:                      # (a cell read short: asked again. Lidar still to come moves no item)
        return Reach(never=True)
    with _lock:
        _memo[key] = got
        while len(_memo) > KEPT:
            _memo.popitem(last=False)
    return got


def near_hubs(reach, frame, box, reach_m):
    """The hubs (indices) of reach with a box within reach_m of the tile box of frame."""
    if not reach.ids:
        return []
    e, n, _ = frame.geodetic_to_enu(reach.la, reach.lo, np.zeros(len(reach.la)))
    e, n = np.asarray(e, np.float64).reshape(-1, 4), np.asarray(n, np.float64).reshape(-1, 4)
    m = reach_m + ROOM_M
    x0, y0, x1, y1 = box
    # (one of these sides must be clear, as in the layouts' own reach test; a NaN is not)
    clear = (e.min(1) - m > x1) | (e.max(1) + m < x0) | (n.min(1) - m > y1) | (n.max(1) + m < y0)
    return np.unique(reach.of[~clear]).tolist()


class OldWay(Exception):
    """This tile must be done with every group laid out."""


class Pick:
    """Which groups of one tile to lay out, asked in the groups' order: not one whose hubs are all out of reach or
    stations found already (the reach test keeps the first of a hub only)."""

    def __init__(self, frame, box, reach_m, found_of):
        self.frame, self.box, self.reach_m, self.found_of = frame, box, reach_m, found_of
        self.found = set()          # the seeds' ids of the stations found
        self.left = set()           # ... and of the hubs in the groups left out that were not found before them

    def wanted(self, reach):
        if reach.never:
            raise OldWay
        near = {reach.ids[k] for k in near_hubs(reach, self.frame, self.box, self.reach_m)} - self.found
        if near & self.left:        # (the earlier group's station, out of reach, may hide this one)
            raise OldWay
        if near:
            return True
        self.left.update(set(reach.ids) - self.found)
        return False

    def add(self, reach, stations):
        """The stations a group's layout gave: found from now on."""
        for k in self.found_of(reach, stations, self.frame):
            self.found.add(reach.ids[k])


def rail_found(reach, stations, frame):
    """The hubs (indices) of reach that stations, laid out in frame, stand at."""
    if not stations:
        return []
    e, n, _ = frame.geodetic_to_enu(reach.hub[:, 0], reach.hub[:, 1], np.zeros(len(reach.hub)))
    out = []
    for st in stations:
        d = dnp.hypot(np.asarray(e) - st.hub[0], np.asarray(n) - st.hub[1])
        at = np.flatnonzero(d < TIE_M)
        if len(at) != 1:            # (not one of the hubs known: another clustering in this frame)
            raise OldWay
        out.append(int(at[0]))
    return out


def bus_found(reach, stations, frame):
    try:
        return [reach.hub.index(st.fid) for st in stations]
    except ValueError:
        raise OldWay from None
