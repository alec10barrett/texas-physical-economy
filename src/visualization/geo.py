"""Minimal polygon tools for GeoJSON in lon/lat (EPSG:4326).

Avoids a geopandas/shapely dependency: rings become matplotlib Paths, and
a point is inside a polygon when it is inside the exterior ring and not
inside any hole. Fine for point-in-polygon at Texas scale; not for area or
distance calculations.
"""

import json
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MplPath


def _polygons_of(geometry):
    if not geometry:
        return []
    kind = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if kind == "Polygon":
        return [coords]
    if kind == "MultiPolygon":
        return list(coords)
    return []


def load_polygons(path, keep_fields=None):
    """Read a GeoJSON FeatureCollection into a list of features:
    {"props": {...}, "parts": [(exterior Path, [hole Paths]), ...],
     "bbox": (min_lon, min_lat, max_lon, max_lat)}"""
    data = json.loads(Path(path).read_text())
    features = []
    for feature in data.get("features", []):
        props = feature.get("properties") or {}
        if keep_fields:
            props = {k: props.get(k) for k in keep_fields}
        parts = []
        xs, ys = [], []
        for polygon in _polygons_of(feature.get("geometry")):
            if not polygon:
                continue
            rings = [np.asarray(ring, dtype=float)[:, :2] for ring in polygon
                     if len(ring) >= 3]
            if not rings:
                continue
            parts.append((MplPath(rings[0]), [MplPath(r) for r in rings[1:]]))
            xs.append(rings[0][:, 0])
            ys.append(rings[0][:, 1])
        if not parts:
            continue
        xs, ys = np.concatenate(xs), np.concatenate(ys)
        features.append({
            "props": props,
            "parts": parts,
            "bbox": (xs.min(), ys.min(), xs.max(), ys.max()),
        })
    return features


def contains(feature, lons, lats):
    """Boolean mask: which points fall inside this feature."""
    lons = np.asarray(lons, dtype=float)
    lats = np.asarray(lats, dtype=float)
    min_x, min_y, max_x, max_y = feature["bbox"]
    inside = np.zeros(len(lons), dtype=bool)
    box = (lons >= min_x) & (lons <= max_x) & (lats >= min_y) & (lats <= max_y)
    if not box.any():
        return inside
    points = np.column_stack([lons[box], lats[box]])
    hit = np.zeros(len(points), dtype=bool)
    for exterior, holes in feature["parts"]:
        part = exterior.contains_points(points)
        for hole in holes:
            part &= ~hole.contains_points(points)
        hit |= part
    inside[box] = hit
    return inside


def assign(features, lons, lats, field):
    """For each point, the `field` value of the first containing feature
    (None if none)."""
    lons = np.asarray(lons, dtype=float)
    out = np.full(len(lons), None, dtype=object)
    for feature in features:
        open_ = out == None  # noqa: E711 - elementwise on object array
        if not open_.any():
            break
        mask = contains(feature, lons, lats) & open_
        out[mask] = feature["props"].get(field)
    return out


def assign_all(features, lons, lats, field, sep="; "):
    """Like assign(), but joins every containing feature's value (for
    overlapping layers such as stacked aquifers)."""
    lons = np.asarray(lons, dtype=float)
    hits = [[] for _ in range(len(lons))]
    for feature in features:
        for i in np.flatnonzero(contains(feature, lons, lats)):
            hits[i].append(str(feature["props"].get(field)))
    return np.array([sep.join(sorted(set(h))) if h else None for h in hits],
                    dtype=object)


def locate(features, lon, lat):
    """Properties of every feature containing a single point."""
    return [f["props"] for f in features if contains(f, [lon], [lat])[0]]


# ---------------------------------------------------------
# Measurements for small areas (parcels): local equal-area projection.
# ---------------------------------------------------------

FEET_PER_DEGREE_LAT = 364_000.0  # ~69.0 mi
SQFT_PER_ACRE = 43_560.0


def _local_feet(ring, lat0):
    pts = np.asarray(ring, dtype=float)[:, :2]
    x = pts[:, 0] * FEET_PER_DEGREE_LAT * np.cos(np.radians(lat0))
    y = pts[:, 1] * FEET_PER_DEGREE_LAT
    return x, y


def rings_area_acres(rings):
    """Area of a polygon given as rings (first = outer, rest = holes)."""
    if not rings:
        return None
    lat0 = float(np.mean(np.asarray(rings[0])[:, 1]))
    total = 0.0
    for i, ring in enumerate(rings):
        x, y = _local_feet(ring, lat0)
        area = 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        total += area if i == 0 else -area
    return total / SQFT_PER_ACRE


def rings_dimensions_ft(rings):
    """Width and height of the outer ring's bounding box, in feet."""
    lat0 = float(np.mean(np.asarray(rings[0])[:, 1]))
    x, y = _local_feet(rings[0], lat0)
    return float(x.max() - x.min()), float(y.max() - y.min())


def nearest_feature_mi(features, lon, lat, field, max_mi=25.0):
    """Nearest feature whose boundary lies within max_mi of the point:
    (value of `field`, distance in miles, measured to boundary vertices).
    Returns None if nothing is that close."""
    dlat = max_mi / 69.0
    dlon = max_mi / (69.0 * max(np.cos(np.radians(lat)), 0.1))
    best = None
    for feature in features:
        min_x, min_y, max_x, max_y = feature["bbox"]
        if (max_x < lon - dlon or min_x > lon + dlon
                or max_y < lat - dlat or min_y > lat + dlat):
            continue
        for exterior, _ in feature["parts"]:
            v = exterior.vertices
            dx = (v[:, 0] - lon) * 69.0 * np.cos(np.radians(lat))
            dy = (v[:, 1] - lat) * 69.0
            d = float(np.sqrt(dx * dx + dy * dy).min())
            if d <= max_mi and (best is None or d < best[1]):
                best = (feature["props"].get(field), d)
    return best
