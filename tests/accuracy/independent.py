"""Independent look-ups the app does not use for the same answer.

Census Geocoder (county, incorporated place, census tract) and the USGS
Elevation Point Query Service. Every function returns a dict with an
"error" key on failure instead of raising, so a failed check is recorded as
"not checked", never as a pass.
"""

import math
import time

import requests

CENSUS = ("https://geocoding.geo.census.gov/geocoder/geographies/"
          "coordinates")
EPQS = "https://epqs.nationalmap.gov/v1/json"
UA = {"User-Agent": "texas-land-check-accuracy-audit"}


def _get(url, params, timeout=30, tries=3):
    last = None
    for attempt in range(tries):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers=UA)
            r.raise_for_status()
            return r.json(), None
        except Exception as exc:  # noqa: BLE001 - record, don't raise
            last = f"{type(exc).__name__}: {exc}"[:200]
            time.sleep(1.5 * (attempt + 1))
    return None, last


def census(lat, lon):
    """County, incorporated place (None if unincorporated) and tract."""
    data, err = _get(CENSUS, {"x": lon, "y": lat,
                              "benchmark": "Public_AR_Current",
                              "vintage": "Current_Current",
                              "format": "json"})
    if err:
        return {"error": err}
    geos = (data.get("result") or {}).get("geographies") or {}
    counties = geos.get("Counties") or []
    places = geos.get("Incorporated Places") or []
    tracts = geos.get("Census Tracts") or []
    if not counties:
        return {"error": "no county returned (outside the US boundary file, "
                         "or in open water)", "county": None}
    return {
        "county": counties[0].get("BASENAME"),
        "county_fips": counties[0].get("GEOID"),
        "place": places[0].get("NAME") if places else None,
        "tract": tracts[0].get("GEOID") if tracts else None,
        "error": None,
    }


def elevation_ft(lat, lon):
    data, err = _get(EPQS, {"x": lon, "y": lat, "units": "Feet",
                            "wkid": 4326, "includeDate": "false"})
    if err:
        return {"error": err}
    value = (data or {}).get("value")
    try:
        value = float(value)
    except (TypeError, ValueError):
        return {"error": f"no elevation value ({value!r})"}
    if value < -1000:  # EPQS sentinel for no data
        return {"error": "no elevation data at point"}
    return {"elevation_ft": value, "error": None}


def offset(lat, lon, north_m, east_m):
    return (lat + north_m / 110_540,
            lon + east_m / (111_320 * math.cos(math.radians(lat))))


def county_line_distance(lat, lon, county, step_m=(250, 500)):
    """Rough distance (m) to a different county, probing N/E/S/W rings of
    points. Returns (distance_m or None if none within the largest step,
    neighbouring county name)."""
    for d in step_m:
        for dn, de in ((d, 0), (-d, 0), (0, d), (0, -d)):
            c = census(*offset(lat, lon, dn, de))
            if c.get("county") and c["county"] != county:
                return d, c["county"]
    return None, None


def haversine_mi(a, b):
    r = 3958.8
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(h))
