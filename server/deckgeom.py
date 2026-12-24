"""BNGE_DECK_GEOM=1 (fork experiment, off): a bridge chain's pair tests by boxes, a map cell's tagged bridge outlines
found once.

Same results as the loops they stand in for (roads._end_step, roads._tie_beside, bridgetypes): only pairs whose boxes are
too far apart for their test are left out, and what does not change between chains (a cell's tagged outlines, their rings in
a frame) is kept on the cell's layer."""
import json
import os

import numpy as np

import dnp

ON = os.environ.get("BNGE_DECK_GEOM", "").strip().lower() in ("1", "on", "true", "yes")
EPS = 1e-3              # m: room on the box tests (far above the rounding of the distances)


def ends_near(ends, p, r):
    """How many of the points ends (n, 2) lie under r of p."""
    d = ends - p
    k = np.flatnonzero((np.abs(d[:, 0]) <= r) & (np.abs(d[:, 1]) <= r))
    return int(np.count_nonzero(dnp.hypot(d[k, 0], d[k, 1]) < r)) if len(k) else 0


class Boxes:
    """The boxes of lines (each (k, >= 2)) grown by room m each: near(p) the lines p may be that near to, in order (a
    line under 2 points: none)."""

    def __init__(self, lines, room):
        n = len(lines)
        self.lo, self.hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
        for k, (ln, r) in enumerate(zip(lines, room)):
            if len(ln) >= 2:
                self.lo[k], self.hi[k] = ln[:, :2].min(0) - (r + EPS), ln[:, :2].max(0) + (r + EPS)
        self.two = np.array([len(ln) >= 2 for ln in lines], bool)

    def near(self, p):
        return np.flatnonzero(self.two & ~((p < self.lo) | (p > self.hi)).any(axis=1)).tolist()


def clear_of(foot, road_lines, gap, dist):
    """bridgetypes._clear_of_roads: lines whose box is gap m off the feet's cannot be nearer."""
    lo, hi = foot.min(0) - gap - EPS, foot.max(0) + gap + EPS
    for ln in road_lines:
        ln = np.asarray(ln, np.float64)[:, :2]
        if len(ln) < 2 or (ln.max(0) < lo).any() or (ln.min(0) > hi).any():
            continue
        if min(dist(q, ln) for q in foot) < gap:
            return False
    return True


class Tagged:
    """One infrastructure row with a tag the bridges read: i, its tag text, its rings (4 points and more, lon / lat)."""
    __slots__ = ("i", "text", "rings", "of", "enu", "_tags")

    def __init__(self, i, text, rings):
        self.i, self.text, self.rings, self.of, self.enu, self._tags = i, text, rings, None, None, False

    def tags(self):
        """The tags, None where they are not JSON."""
        if self._tags is False:
            try:
                self._tags = json.loads(self.text)
            except ValueError:
                self._tags = None
        return self._tags

    def rings_in(self, frame):
        """[(ring (k, 2) in frame, its box's low, high)] (kept for the last frame asked: a store keeps one)."""
        kept = self.enu
        if kept is not None and kept[0] is frame:
            return kept[1]
        got = []
        for ring in self.rings:
            e, n, _ = frame.geodetic_to_enu(ring[:, 1], ring[:, 0], 0.0)
            r = np.c_[e, n]
            r.setflags(write=False)         # (shared by the chains)
            got.append((r, r.min(0) - EPS, r.max(0) + EPS))
        self.enu = (frame, got)
        return got


def tagged(f, needle):
    """The Tagged bridge areas (kind 3; subtype bridge where the layer has subtypes) of layer f whose tags hold needle
    ('"colour"' or 'bridge:structure'), in order: found once per layer object."""
    kept = f.__dict__.get("_deckgeom_tagged")
    if kept is None:
        tags, sub = f.attrs.get("tags"), f.attrs.get("subtype")
        kept = []
        if tags is not None:
            for i in np.flatnonzero(np.asarray(f.kind) == 3).tolist():
                t = str(tags[i])
                if ('"colour"' in t or "bridge:structure" in t) and (sub is None or str(sub[i]) == "bridge"):
                    rings = [np.asarray(part[0], np.float64) for part in f.parts(i)]
                    kept.append(Tagged(i, t, [r for r in rings if len(r) >= 4]))
        f.__dict__["_deckgeom_tagged"] = kept
    return [r for r in kept if needle in r.text]


def osm_tagged(frame, parts, feats_list, key, with_outline, inside):
    """bridgetypes._osm_tagged."""
    from polygon import Path
    pts = np.concatenate([np.asarray(xy, np.float64) for xy, _, _ in parts])
    lo, hi = pts.min(0), pts.max(0)
    best = None
    for f in feats_list:
        if f is None or not len(f):
            continue
        for row in tagged(f, "bridge:structure" if key == "bridge:structure" else '"colour"'):
            if f'"{key}"' not in row.text or row.tags() is None:
                continue
            for ring, rlo, rhi in row.rings_in(frame):
                if (rhi < lo).any() or (rlo > hi).any():
                    continue
                share = float(Path(ring).contains_points(pts).mean())
                if share >= inside and (best is None or share > best[0]):
                    best = (share, row.tags().get(key), ring)
    if best is None:
        return None
    return (best[1], best[2]) if with_outline else best[1]


def osm_outlines(frame, parts, feats_list, min_m, in_rings):
    """bridgetypes._osm_outlines."""
    lines = [np.asarray(xy, np.float64) for xy, _, _ in parts if len(xy) >= 2]
    out, seen, groups = [], set(), {}
    for f in feats_list:
        if f is None or not len(f):
            continue
        for row in tagged(f, "bridge:structure"):
            i = row.i
            fid = str(f.ids[i]) if hasattr(f, "ids") else (id(f), i)
            if fid in seen:
                continue
            seen.add(fid)
            td = row.tags()
            if td is None:
                continue
            name = str(f.attrs["name"][i]) if "name" in f.attrs else ""
            key = (name, str(td.get("bridge:structure"))) if name else ("#" + str(fid), "")
            for got in row.rings_in(frame):
                groups.setdefault(key, (td, []))[1].append(got)
    if not groups:
        return out
    boxes = [(ln.min(0), ln.max(0)) for ln in lines]
    for td, rings in groups.values():
        held = 0.0
        only = [r for r, _lo, _hi in rings]
        for ln, (lo, hi) in zip(lines, boxes):
            if all((rhi < lo).any() or (rlo > hi).any() for _r, rlo, rhi in rings):
                continue                # (no point of the line in any ring)
            m = in_rings(only, ln)
            seg = dnp.hypot(*np.diff(ln, axis=0).T)
            held += float(seg[m[1:] & m[:-1]].sum())
        if held >= min_m:
            out.append((dict(td), only))
    return out
