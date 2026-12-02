"""How much of a tract's boundary fronts a mapped public road, and how many
lots that frontage could hold without building new roads. Pure numpy."""

import math

import numpy as np

FT_PER_M = 3.28084
STEP_M = 5.0


def _to_m(points, lat0, lon0):
    fx = 111_320 * math.cos(math.radians(lat0))
    return np.column_stack([(points[:, 0] - lon0) * fx,
                            (points[:, 1] - lat0) * 110_540])


def frontage_ft(rings, named_roads, buffer_m=30.0):
    """Feet of tract boundary within buffer_m of any mapped road, and which
    roads. Returns {"total_ft", "by_road": {name: ft}} or None without an
    outline."""
    if not rings:
        return None
    outer = np.asarray(rings[0], dtype=float)[:, :2]
    lat0, lon0 = float(outer[:, 1].mean()), float(outer[:, 0].mean())
    # densify every ring edge into ~5 m pieces
    pieces = []
    for ring in rings:
        pts = _to_m(np.asarray(ring, dtype=float)[:, :2], lat0, lon0)
        for a, b in zip(pts[:-1], pts[1:]):
            length = float(np.hypot(*(b - a)))
            n = max(1, int(math.ceil(length / STEP_M)))
            t = (np.arange(n) + 0.5) / n
            mids = a + np.outer(t, b - a)
            pieces.append((mids, np.full(n, length / n)))
    if not pieces:
        return {"total_ft": 0.0, "by_road": {}}
    mids = np.vstack([m for m, _ in pieces])
    lengths = np.concatenate([w for _, w in pieces])
    near_any = np.zeros(len(mids), dtype=bool)
    by_road = {}
    for name, paths in named_roads or []:
        near = np.zeros(len(mids), dtype=bool)
        for path in paths:
            pts = _to_m(np.asarray(path, dtype=float)[:, :2], lat0, lon0)
            for a, b in zip(pts[:-1], pts[1:]):
                d = b - a
                length2 = float(d @ d)
                if length2 == 0:
                    dist = np.hypot(*(mids - a).T)
                else:
                    t = np.clip(((mids - a) @ d) / length2, 0, 1)
                    dist = np.hypot(*(mids - (a + np.outer(t, d))).T)
                near |= dist <= buffer_m
        if near.any():
            by_road[name] = by_road.get(name, 0.0) + float(
                lengths[near & ~near_any].sum()) * FT_PER_M
        near_any |= near
    return {"total_ft": float(lengths[near_any].sum()) * FT_PER_M,
            "by_road": {k: v for k, v in by_road.items() if v > 0}}


def min_frontage_for_area(lot_acres, max_depth_to_width):
    """Narrowest frontage (ft) a lot of this size can have without being
    deeper than max_depth_to_width times its width: sqrt(area / ratio)."""
    return math.sqrt(lot_acres * 43_560 / max_depth_to_width)


def lots_by_frontage(total_ft, min_frontage_ft):
    """(fewest, most) lots that fit along existing road frontage: the most
    uses the smallest per-lot frontage, the fewest the largest."""
    low_ft, high_ft = min_frontage_ft
    return int(total_ft // high_ft), int(total_ft // low_ft)
