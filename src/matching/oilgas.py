"""Oil and gas wells near a point, from the Railroad Commission of Texas.

Source: RRC Public GIS Viewer map service, "Well Locations" layer
  https://gis.rrc.texas.gov/server/rest/services/rrc_public/
    RRC_Public_Viewer_Srvs/MapServer/1
Well types come from the SYMNUM code, defined in Appendix A of the RRC
"Digital Map Information User Guide" (saved under data/raw/external/rrc/).
"""

import math

import requests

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
    data = response.json()
    if "error" in data:
        raise requests.RequestException(str(data["error"]))
    return data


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
