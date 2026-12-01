"""The best building spot on a tract, for pricing the driveway, power line
and site work.

Rule: among cells inside the tract that are under the slope limit and
outside the 100-year floodplain, find connected areas; the building spot is
in the largest one (if it's at least a house pad), at the cell nearest a
mapped public road. Pure numpy/scipy; no network.
"""

import math

import numpy as np
from matplotlib.path import Path as MplPath
from scipy import ndimage

SQM_PER_ACRE = 4046.86
FT_PER_M = 3.28084


def _cell_centers(bbox, shape):
    x0, y0, x1, y1 = bbox
    h, w = shape
    xs = x0 + (np.arange(w) + 0.5) * (x1 - x0) / w
    ys = y1 - (np.arange(h) + 0.5) * (y1 - y0) / h
    return np.meshgrid(xs, ys)


def _in_flood(cx, cy, flood_rings):
    """Cells inside any 100-year floodplain polygon (even-odd per
    feature)."""
    points = np.column_stack([cx.ravel(), cy.ravel()])
    hit = np.zeros(len(points), dtype=bool)
    for feature_rings in flood_rings or []:
        count = np.zeros(len(points), dtype=int)
        for ring in feature_rings:
            count += MplPath(np.asarray(ring, dtype=float)[:, :2]
                             ).contains_points(points)
        hit |= count % 2 == 1
    return hit.reshape(cx.shape)


def _segments_m(paths, lat0, lon0):
    """Road segments as (ax, ay, bx, by) arrays in meters from (lon0,
    lat0)."""
    fx = 111_320 * math.cos(math.radians(lat0))
    fy = 110_540
    segs = []
    for path in paths:
        pts = np.asarray(path, dtype=float)[:, :2]
        if len(pts) < 2:
            continue
        xy = np.column_stack([(pts[:, 0] - lon0) * fx,
                              (pts[:, 1] - lat0) * fy])
        segs.append(np.hstack([xy[:-1], xy[1:]]))
    return np.vstack(segs) if segs else np.empty((0, 4))


def _distance_to_segments(px, py, segs):
    """Min distance (m) from each point to any segment."""
    if len(segs) == 0:
        return np.full(px.shape, np.inf)
    best = np.full(px.shape, np.inf)
    for ax, ay, bx, by in segs:
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        if length == 0:
            t = np.zeros_like(px)
        else:
            t = np.clip(((px - ax) * dx + (py - ay) * dy) / length, 0, 1)
        d = np.hypot(px - (ax + t * dx), py - (ay + t * dy))
        best = np.minimum(best, d)
    return best


def best_homesite(terrain, flood_rings, named_roads, max_slope_pct,
                  pad_acres):
    """Returns a dict:
      found: True if a flat, flood-free area of at least pad_acres exists
      area_acres: size of the area the spot is in (largest such area)
      flat_acres: all cells under the slope limit and out of the floodplain
      lat, lon: the spot (cell nearest a road within the largest area)
      road_distance_ft, road_name: straight-line distance from the spot
        to the nearest mapped road, and that road (None without road lines)
    named_roads: [(name, paths)] from matching.land_context.road_access.
    or None without slope data."""
    if not terrain or terrain.get("slope_grid") is None:
        return None
    grid = np.asarray(terrain["slope_grid"], dtype=float)
    inside = np.isfinite(grid)
    if not inside.any():
        return None
    cx, cy = _cell_centers(terrain["bbox"], grid.shape)
    ok = inside & (grid < max_slope_pct)
    if flood_rings:
        ok &= ~_in_flood(cx, cy, flood_rings)
    cell_acres = terrain["cell_dx_m"] * terrain["cell_dy_m"] / SQM_PER_ACRE
    labels, n = ndimage.label(ok, structure=np.ones((3, 3)))
    sizes = (ndimage.sum(ok, labels, range(1, n + 1)) * cell_acres
             if n else np.array([]))
    flat_acres = float(ok.sum() * cell_acres)
    if not n or sizes.max() < pad_acres:
        return {"found": False, "flat_acres": flat_acres,
                "area_acres": float(sizes.max()) if n else 0.0,
                "lat": None, "lon": None, "road_distance_ft": None,
                "road_name": None}
    best = int(np.argmax(sizes)) + 1
    region = labels == best
    # The cell nearest a road is always on the area's edge.
    area = region & ~ndimage.binary_erosion(region)
    lat0 = float(cy[region].mean())
    lon0 = float(cx[region].mean())
    fx = 111_320 * math.cos(math.radians(lat0))
    fy = 110_540
    px = (cx[area] - lon0) * fx
    py = (cy[area] - lat0) * fy
    best_d, best_i, best_name = np.inf, None, None
    for name, paths in named_roads or []:
        dist = _distance_to_segments(px, py, _segments_m(paths, lat0, lon0))
        i = int(np.argmin(dist))
        if dist[i] < best_d:
            best_d, best_i, best_name = float(dist[i]), i, name
    if best_i is None:  # no roads: the middle of the area
        best_i = int(np.argmin(px * px + py * py))
    return {
        "found": True,
        "area_acres": float(sizes[best - 1]),
        "flat_acres": flat_acres,
        "lat": float(cy[area][best_i]), "lon": float(cx[area][best_i]),
        "road_distance_ft": (best_d * FT_PER_M if np.isfinite(best_d)
                             else None),
        "road_name": best_name,
    }
