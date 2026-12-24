"""BNGE_TUNNEL_SPOT=1 (a fork experiment, default off): which mapped tunnels can be over a teleport's spot, by their
lines alone (earthd.Server.tunnel_floor).

A declared teleport asks for the floor of a tunnel at its spot. Any tunnel whose bounding box came within
TUNNEL_NEAR_M + roads.NEAR_M of the spot had its whole chain solved for the answer, and the chain's ends plan the map
cells they stand in: in the server's main process, in the seconds after the teleport, for a tunnel 73 m away (downtown
Chicago) that the floor question then left out at once (roads.tunnel_floor_at takes the tubes over the spot only).
Here a tunnel is solved only when its road's mapped line, or its tunnel piece's (portals carried on), comes within its
tube's half width and MARGIN_M of the spot. The margin is wider than anything a solve moves a tube by along or across
its line (roads.PORTAL_EXTEND_MAX_M, 25 m); the solved tubes' own test is unchanged, so the answer is the same."""
import os

import numpy as np

import dnp

ON = os.environ.get("BNGE_TUNNEL_SPOT", "0") == "1"
MARGIN_M = 40.0             # m past a tube's half width its mapped line may lie from the spot and still be solved


def _dist(ll, frame, e, n):
    """The distance (m) of (e, n) in frame from the lon / lat line ll (k, 2); inf without a point."""
    ll = np.asarray(ll, np.float64)
    if not len(ll):
        return np.inf
    x, y, _ = frame.geodetic_to_enu(ll[:, 1], ll[:, 0], np.zeros(len(ll)))
    p = np.stack([np.asarray(x, np.float64) - e, np.asarray(y, np.float64) - n], 1)
    if len(p) == 1:
        return float(dnp.hypot(p[0, 0], p[0, 1]))
    a, ab = p[:-1], np.diff(p, axis=0)
    t = np.clip(-(a * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
    return float(np.min(dnp.hypot(*(a + t[:, None] * ab).T)))


def features(cells_feats, frame, e, n):
    """The set of the map features (roadsys.feature ids: ChainView.parts' `features`) of these cells' roads with a
    tunnel that may be over (e, n) of frame. A line this cannot measure (not finite) counts as near."""
    import roadmesh
    import roads
    import roadsys
    out = set()
    for feats in cells_feats:
        if feats is None or not len(feats):
            continue
        specs = roads.tunnel_specs(feats)
        for i in range(len(feats)):
            if specs[i] is None:
                continue
            reach = specs[i].width / 2 + roadmesh.TUNNEL_SHOULDER + MARGIN_M
            lines = [ring for part in feats.parts(i) for ring in part] + list(roads.tunnel_parts(feats, i))
            if any(not _dist(ll, frame, e, n) > reach for ll in lines):
                out.add(roadsys.feature(str(feats.ids[i])))
    return out
