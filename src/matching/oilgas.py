"""Oil and gas wells near a point, from the Railroad Commission of Texas.

Source: RRC Public GIS Viewer map service, "Well Locations" layer
  https://gis.rrc.texas.gov/server/rest/services/rrc_public/
    RRC_Public_Viewer_Srvs/MapServer/1
Well types come from the SYMNUM code, defined in Appendix A of the RRC
"Digital Map Information User Guide" (saved under data/raw/external/rrc/).
"""

import json
import math
import time

import numpy as np
import requests
from matplotlib.path import Path as MplPath

from matching.service_guard import (checked_json, layer_has_features,
                                    require_layer_nonempty)

LAYER = ("https://gis.rrc.texas.gov/server/rest/services/rrc_public/"
         "RRC_Public_Viewer_Srvs/MapServer/1")
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")

INJECTION_DISPOSAL = {11, 21, 22, 23, 104, 105, 106, 107, 124, 125, 126,
                      127, 144, 145, 146, 147}
PRODUCING = {4, 5, 6, 19, 20}  # oil, gas, oil/gas, shut-in oil/gas
PLUGGED = {7, 8, 10, 116, 117, 118, 119, 136, 137, 138, 139, 152, 153, 154,
           155}
DRY_HOLE = {3}
PERMITTED = {2}


def category(symnum):
    if symnum in INJECTION_DISPOSAL:
        return "Injection / disposal"
    if symnum in PRODUCING:
        return "Oil or gas (incl. shut-in)"
    if symnum in PLUGGED:
        return "Plugged"
    if symnum in DRY_HOLE:
        return "Dry hole"
    if symnum in PERMITTED:
        return "Permitted location"
    return "Other"


def _query(params, timeout):
    response = requests.get(f"{LAYER}/query", params=params, timeout=timeout,
                            headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    return checked_json(response, ("features", "count"))


def _miles(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * 3958.8 * math.asin(math.sqrt(a))


def nearby(lat, lon, miles=3.0, timeout=20):
    """Counts of oil and gas wells by category within `miles`, plus the
    distance to the nearest injection/disposal well."""
    base = {
        "geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint",
        "inSR": 4326, "distance": miles, "units": "esriSRUnit_StatuteMile",
        "spatialRel": "esriSpatialRelIntersects", "f": "json",
    }
    stats = _query({
        **base,
        "outStatistics": '[{"statisticType":"count","onStatisticField":'
                         '"OBJECTID","outStatisticFieldName":"n"}]',
        "groupByFieldsForStatistics": "SYMNUM",
    }, timeout)
    counts = {}
    for feature in stats.get("features", []):
        attrs = {k.lower(): v for k, v in feature["attributes"].items()}
        name = category(int(attrs.get("symnum") or 0))
        counts[name] = counts.get(name, 0) + int(attrs.get("n") or 0)
    if not counts:
        # No wells within the radius is only believable if the layer holds
        # wells at all.
        require_layer_nonempty(LAYER, "the Railroad Commission well layer",
                               timeout, post=False)

    nearest = None
    if counts.get("Injection / disposal"):
        codes = ",".join(str(c) for c in sorted(INJECTION_DISPOSAL))
        points = _query({
            **base, "where": f"SYMNUM IN ({codes})",
            "outFields": "OBJECTID", "returnGeometry": "true", "outSR": 4326,
        }, timeout)
        distances = [
            _miles(lat, lon, f["geometry"]["y"], f["geometry"]["x"])
            for f in points.get("features", []) if f.get("geometry")
        ]
        nearest = round(min(distances), 1) if distances else None
    return {"miles": miles, "counts": counts,
            "nearest_injection_mi": nearest,
            "total": sum(counts.values())}


# ---------------------------------------------------------
# Pipelines and horizontal wells crossing or near a tract
# ---------------------------------------------------------

PIPELINES_LAYER = LAYER.rsplit("/", 1)[0] + "/13"
HORIZONTAL_LAYER = LAYER.rsplit("/", 1)[0] + "/10"


def _post_query(url, data, timeout):
    for attempt in range(4):
        try:
            response = requests.post(f"{url}/query", data=data,
                                     timeout=timeout,
                                     headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            return checked_json(response, ("features", "count"))
        except (requests.RequestException, ValueError):
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def _length_inside_ft(paths, rings):
    """Length of polyline paths inside the tract, by densifying segments."""
    shapes = [MplPath(np.asarray(r, dtype=float)[:, :2]) for r in rings]
    lat0 = float(np.mean(np.asarray(rings[0])[:, 1]))
    fx = 364_000.0 * math.cos(math.radians(lat0))
    total = 0.0
    for path in paths:
        pts = np.asarray(path, dtype=float)[:, :2]
        for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:]):
            seg_ft = math.hypot((x2 - x1) * fx, (y2 - y1) * 364_000.0)
            steps = max(2, int(seg_ft // 25) + 1)
            xs = np.linspace(x1, x2, steps)
            ys = np.linspace(y1, y2, steps)
            mids = np.column_stack([(xs[:-1] + xs[1:]) / 2,
                                    (ys[:-1] + ys[1:]) / 2])
            inside = np.zeros(len(mids), dtype=int)
            for shape in shapes:
                inside += shape.contains_points(mids)
            total += seg_ft * float(np.mean(inside % 2 == 1))
    return total


def surface_constraints(rings, buffer_ft=500, nearby_mi=1.0, timeout=30):
    """Pipelines crossing (or within buffer_ft of) the tract, and horizontal
    well paths under or near it."""
    geometry = json.dumps({"rings": rings, "spatialReference": {"wkid": 4326}})
    common = {"geometry": geometry, "geometryType": "esriGeometryPolygon",
              "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
              "f": "json"}
    pipes = _post_query(PIPELINES_LAYER, {
        **common, "distance": buffer_ft, "units": "esriSRUnit_Foot",
        "outFields": "OPERATOR,COMMODITY_DESCRIPTION,DIAMETER,STATUS,"
                     "SYSTEM_TYPE,INTERSTATE",
        "returnGeometry": "true", "outSR": 4326}, timeout)
    pipelines = []
    for feature in pipes.get("features", []):
        attrs = feature.get("attributes", {})
        paths = (feature.get("geometry") or {}).get("paths") or []
        inside = _length_inside_ft(paths, rings) if paths else 0.0
        pipelines.append({
            "operator": (attrs.get("OPERATOR") or "").strip() or None,
            "commodity": (attrs.get("COMMODITY_DESCRIPTION") or "").strip()
            or None,
            "diameter_in": attrs.get("DIAMETER"),
            "status": (attrs.get("STATUS") or "").strip() or None,
            "system_type": (attrs.get("SYSTEM_TYPE") or "").strip() or None,
            "interstate": attrs.get("INTERSTATE"),
            "feet_inside": inside,
            "paths": paths,
        })
    if not pipelines:
        require_layer_nonempty(PIPELINES_LAYER,
                               "the Railroad Commission pipeline layer",
                               timeout)
    under = _post_query(HORIZONTAL_LAYER, {**common,
                                           "returnCountOnly": "true"}, timeout)
    near = _post_query(HORIZONTAL_LAYER, {
        **common, "distance": nearby_mi, "units": "esriSRUnit_StatuteMile",
        "returnCountOnly": "true"}, timeout)
    return {
        "pipelines": pipelines,
        "pipeline_feet_inside": sum(p["feet_inside"] for p in pipelines),
        "crossing": [p for p in pipelines if p["feet_inside"] > 0],
        "horizontal_under": int(under["count"]),
        "horizontal_nearby": int(near["count"]),
        "buffer_ft": buffer_ft, "nearby_mi": nearby_mi,
    }
