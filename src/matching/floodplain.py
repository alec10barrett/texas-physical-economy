"""FEMA flood zones on a tract, from the National Flood Hazard Layer (NFHL).

Source: FEMA NFHL map service, layer 28 "Flood Hazard Zones"
  https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28

The share of the tract in each zone is estimated by sampling a grid of
points inside the tract outline and testing them against the returned flood
polygons (no GIS library needed). The 1%-annual-chance floodplain ("Special
Flood Hazard Area") is SFHA_TF = 'T' (zones A, AE, AH, AO, AR, A99, V, VE);
the regulatory floodway is ZONE_SUBTY 'FLOODWAY'.

Coverage caveat: where FEMA has no digital flood map (NFHL), the query
returns nothing; that means "not mapped", not "no flood risk".
"""

import json
import time

import numpy as np
import requests
from matplotlib.path import Path as MplPath

LAYER = ("https://hazards.fema.gov/arcgis/rest/services/public/NFHL/"
         "MapServer/28")
AVAILABILITY = ("https://hazards.fema.gov/arcgis/rest/services/public/NFHL/"
                "MapServer/0")
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
SAMPLES = 4000


def _post(url, data, timeout, retries=4):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    for attempt in range(retries):
        try:
            response = session.post(url, data=data, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            if "error" in payload:
                raise requests.RequestException(str(payload["error"]))
            return payload
        except (requests.RequestException, ValueError):
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))


def _paths(rings):
    return [MplPath(np.asarray(ring, dtype=float)[:, :2]) for ring in rings]


def _inside(paths, points):
    """Even-odd containment across rings (holes subtract)."""
    count = np.zeros(len(points), dtype=int)
    for path in paths:
        count += path.contains_points(points)
    return count % 2 == 1


def sample_points(rings, n=SAMPLES):
    outer = np.asarray(rings[0], dtype=float)[:, :2]
    (x0, y0), (x1, y1) = outer.min(axis=0), outer.max(axis=0)
    side = int(np.ceil(np.sqrt(n * 1.6)))
    xs, ys = np.meshgrid(np.linspace(x0, x1, side), np.linspace(y0, y1, side))
    grid = np.column_stack([xs.ravel(), ys.ravel()])
    return grid[_inside(_paths(rings), grid)]


def flood_zones(rings, timeout=60):
    """Share of the tract in each FEMA flood zone, the 1% floodplain and the
    floodway. Returns {"mapped": False} where no digital flood map exists."""
    geometry = json.dumps({"rings": rings, "spatialReference": {"wkid": 4326}})
    common = {"geometry": geometry, "geometryType": "esriGeometryPolygon",
              "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
              "f": "json"}
    payload = _post(f"{LAYER}/query", {
        **common, "outFields": "FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE",
        "returnGeometry": "true", "outSR": 4326,
        "geometryPrecision": 6, "maxAllowableOffset": 0.00002,
    }, timeout)
    features = payload.get("features", [])
    if not features:
        available = _post(f"{AVAILABILITY}/query", {
            **common, "returnCountOnly": "true"}, timeout)
        return {"mapped": bool(available.get("count")), "zones": {},
                "sfha_share": 0.0, "floodway_share": 0.0, "features": 0}

    points = sample_points(rings)
    if len(points) == 0:
        return None
    zone_of = np.full(len(points), None, dtype=object)
    sfha = np.zeros(len(points), dtype=bool)
    floodway = np.zeros(len(points), dtype=bool)
    for feature in features:
        attrs = feature.get("attributes", {})
        rings_f = (feature.get("geometry") or {}).get("rings")
        if not rings_f:
            continue
        hit = _inside(_paths(rings_f), points)
        zone = attrs.get("FLD_ZONE") or "Unknown"
        subtype = (attrs.get("ZONE_SUBTY") or "").upper()
        label = ("Floodway" if "FLOODWAY" in subtype else
                 "0.2% (500-year)" if zone == "X" and "0.2" in subtype else
                 zone)
        zone_of[hit & (zone_of == None)] = label  # noqa: E711
        if attrs.get("SFHA_TF") == "T":
            sfha |= hit
        if "FLOODWAY" in subtype:
            floodway |= hit
    labels, counts = np.unique(
        np.where(zone_of == None, "Unmapped", zone_of).astype(str),  # noqa
        return_counts=True)
    return {
        "mapped": True,
        "zones": {str(k): float(v) / len(points)
                  for k, v in zip(labels, counts)},
        "sfha_share": float(sfha.mean()),
        "floodway_share": float(floodway.mean()),
        "features": len(features),
        "samples": int(len(points)),
        "flood_rings": [f["geometry"]["rings"] for f in features
                        if (f.get("attributes", {}).get("SFHA_TF") == "T"
                            and (f.get("geometry") or {}).get("rings"))],
    }
