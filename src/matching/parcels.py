"""Parcel lookups (TxGIO StratMap Land Parcels) and privacy-safe summaries.

The parcel service returns owner names and mailing addresses. Those are
reduced here to an owner *type* and never stored or shown, following the
project rule against republishing personal details.
"""

import math
import os
import time
import re

import requests

from http_identity import USER_AGENT  # noqa: E402

from matching.service_guard import BadServiceReply, checked_json

IDENTIFY_URL = (
    "https://feature.geographic.texas.gov/arcgis/rest/services/Parcels/"
    "stratmap_land_parcels_48_most_recent/MapServer/identify"
)
SOURCE_PAGE = "https://geographic.texas.gov/ (StratMap Land Parcels)"
MAX_PARCEL_ACRES = 50_000

_GOVERNMENT = re.compile(
    r"\b(CITY OF|COUNTY|STATE OF TEXAS|UNITED STATES|USA\b|U S A|ISD\b|"
    r"INDEPENDENT SCHOOL|SCHOOL DIST|MUNICIPAL UTILITY|\bMUD\b|"
    r"WATER (SUPPLY )?(CORP|DISTRICT|AUTHORITY)|AUTHORITY|UNIVERSITY|"
    r"TXDOT|DEPARTMENT OF|DEPT OF|COMMISSIONERS|VILLAGE OF|TOWN OF)"
)
_RELIGIOUS = re.compile(r"\b(CHURCH|DIOCESE|MINISTR|CONGREGATION|TEMPLE|"
                        r"MOSQUE|BAPTIST|METHODIST|CATHOLIC)")
_TRUST = re.compile(r"\b(TRUST|TRUSTEE|TRS\b|ESTATE OF|EST OF|\bESTATE\b|"
                    r"LIVING TR|REVOCABLE|IRREVOCABLE)")
_BUSINESS = re.compile(
    r"\b(LLC|L L C|INC|INCORPORATED|CORP|CORPORATION|LTD|LP|L P|LLP|"
    r"COMPANY|CO\b|PARTNERS|PARTNERSHIP|HOLDINGS|PROPERTIES|INVESTMENTS|"
    r"DEVELOPMENT|DEVELOPERS|HOMES|BUILDERS|RANCH|RANCHES|FARMS|ENTERPRISES|"
    r"GROUP|VENTURES|LAND\b|REALTY|ASSOCIATES|ASSOCIATION|HOA\b|"
    r"OWNERS ASSOC|CAPITAL|FUND)"
)


def owner_type(owner_name):
    """Classify an owner name; the name itself is not kept."""
    if not isinstance(owner_name, str) or owner_name.strip() in ("", "Null"):
        return "Unknown"
    name = owner_name.upper()
    if _GOVERNMENT.search(name):
        return "Government"
    if _RELIGIOUS.search(name):
        return "Religious"
    if _TRUST.search(name):
        return "Trust or estate"
    if _BUSINESS.search(name):
        return "Business or partnership"
    return "Individual"


# Texas Comptroller (PTAD) state property category codes, by first letter
# (or two characters where they matter).
_LAND_USE = {
    "A": "Single-family residential",
    "B": "Multifamily residential",
    "C": "Vacant lot",
    "D1": "Agricultural / open-space land",
    "D2": "Farm or ranch improvements",
    "D": "Agricultural / open-space land",
    "E": "Rural land (not ag-qualified) with homes",
    "F1": "Commercial",
    "F2": "Industrial",
    "F": "Commercial / industrial",
    "G": "Oil, gas, minerals",
    "J": "Utilities",
    "L": "Business personal property",
    "M": "Mobile home",
    "O": "Residential inventory",
    "S": "Special inventory",
    "X": "Exempt (government, religious, etc.)",
}


def land_use_category(code):
    if not isinstance(code, str) or code.strip() in ("", "Null"):
        return "Unknown"
    code = code.strip().upper()
    return _LAND_USE.get(code[:2]) or _LAND_USE.get(code[:1]) or "Other"


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def summarize(attributes):
    """Privacy-safe parcel summary from identify attributes."""
    attrs = {k.lower(): v for k, v in (attributes or {}).items()}
    legal = _number(attrs.get("legal_area"))
    gis = _number(attrs.get("gis_area"))
    year_built = _number(attrs.get("year_built"))
    # Some appraisal rolls record legal area in square feet. Prefer the
    # legal acreage unless it disagrees with the mapped area by more than
    # 2x, and drop anything larger than any real Texas parcel.
    acres, source = legal, "legal"
    if gis and (not legal or not 0.5 <= legal / gis <= 2):
        acres, source = gis, "gis"
    if acres and acres > MAX_PARCEL_ACRES:
        acres, source = None, None
    return {
        "acres": round(acres, 2) if acres else None,
        "acres_source": source if acres else None,
        "owner_type": owner_type(attrs.get("owner_name")),
        "land_use": land_use_category(attrs.get("stat_land_use")),
        "land_use_code": (attrs.get("stat_land_use")
                          if attrs.get("stat_land_use") not in ("Null", "")
                          else None),
        "market_value": _number(attrs.get("mkt_value")),
        "land_value": _number(attrs.get("land_value")),
        "improvement_value": _number(attrs.get("imp_value")),
        "year_built": int(year_built) if year_built and year_built > 1800
        else None,
        "appraisal_district": attrs.get("source"),
        "county": (attrs.get("county") or "").strip().title() or None,
        "tax_year": attrs.get("tax_year"),
        # Some appraisal rolls use 0 as a placeholder for "no ID".
        "parcel_id": (attrs.get("prop_id")
                      if attrs.get("prop_id") not in (None, "Null", "", "0", 0)
                      else None),
    }


def record_problem(parcel, mapped_acres, max_ratio, min_value_per_acre,
                   value_check_min_acres):
    """Why a parcel record can't be trusted for counting homesites, or None.
    Plain words for the buyer; thresholds come from config/checks.yaml.
    The record's acreage can disagree with its own outline (a polygon for
    part of the record, or a unit mix-up), or sit far outside any real Texas
    tract."""
    if not parcel:
        return None
    acres = parcel.get("acres")
    if mapped_acres and mapped_acres > MAX_PARCEL_ACRES:
        return (f"its mapped outline is {mapped_acres:,.0f} acres, larger "
                "than any real Texas tract")
    if acres and mapped_acres:
        ratio = max(acres, mapped_acres) / min(acres, mapped_acres)
        if ratio > max_ratio:
            return (f"the record says {acres:,.1f} acres but its mapped "
                    f"outline covers {mapped_acres:,.1f}")
    land = parcel.get("land_value")
    if (acres and acres >= value_check_min_acres and land
            and land / acres < min_value_per_acre):
        return (f"the record says {acres:,.0f} acres but a land value of "
                f"only ${land:,.0f}")
    return None


def _contains(rings, lon, lat):
    """Even-odd ray casting across all rings (holes handled)."""
    inside = False
    for ring in rings or []:
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i][0], ring[i][1]
            x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
            if (y1 > lat) != (y2 > lat):
                x_cross = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
                if lon < x_cross:
                    inside = not inside
    return inside


# The parcel service sometimes answers a point that has a parcel with an
# empty list (valid JSON, no error), most visibly while it recovers from an
# outage: measured on 2026-12-10, 19 of 28 asks for one Hays County point
# came back empty, in bursts. A single empty answer is therefore not
# believed. It is asked again; if it stays empty, a point that always has a
# parcel must answer EVERY time it is asked (a healthy service never misses
# it). If the check point misses even once the service is treated as
# failing ("couldn't check"), not as "no parcel here". Assumptions: 3 empty
# answers in a row from a service that passes the check means there really
# is no parcel (a lake, a road); a degraded service passing 3 checks by luck
# is rare enough (about 3% at a 68% empty rate) to accept.
# More patience for batch work against a degraded service (the accuracy
# audit sets TPEO_PARCEL_EMPTY_RETRIES=8); the default suits a live request.
EMPTY_RETRIES = int(os.environ.get("TPEO_PARCEL_EMPTY_RETRIES", "2"))
EMPTY_RETRY_PAUSE_S = 1.0
CANARY_POINT = (30.76, -98.27)      # 53 acres of raw land near Burnet
CANARY_OK_TTL_S = 300               # a healthy verdict is remembered
CANARY_BAD_TTL_S = 60               # a failing one, so we don't hammer it
_canary = {"checked": 0.0, "ok": None}


def _require_working_service(session, timeout):
    """Raise unless the check point answers every time it is asked."""
    now = time.time()
    if _canary["ok"] is not None:
        ttl = CANARY_OK_TTL_S if _canary["ok"] else CANARY_BAD_TTL_S
        if now - _canary["checked"] < ttl:
            if _canary["ok"]:
                return
            raise BadServiceReply(_CANARY_MESSAGE)
    for attempt in range(EMPTY_RETRIES + 1):
        if not _ask(*CANARY_POINT, 4, session, timeout, False):
            _canary.update(ok=False, checked=now)
            raise BadServiceReply(_CANARY_MESSAGE)
        if attempt < EMPTY_RETRIES:
            time.sleep(EMPTY_RETRY_PAUSE_S)
    _canary.update(ok=True, checked=now)


_CANARY_MESSAGE = (
    "the parcel service is returning empty answers for a point that has a "
    "parcel (it may be recovering from an outage)")


def _identify(lat, lon, tolerance_px, session, timeout, geometry=True):
    """Parcels at a point. An empty answer is asked again, then checked
    against a known point, before it is believed (see above)."""
    results = _ask(lat, lon, tolerance_px, session, timeout, geometry)
    for _ in range(EMPTY_RETRIES):
        if results:
            return results
        time.sleep(EMPTY_RETRY_PAUSE_S)
        results = _ask(lat, lon, tolerance_px, session, timeout, geometry)
    if not results:
        _require_working_service(session, timeout)
    return results


def _ask(lat, lon, tolerance_px, session, timeout, geometry=True):
    # The layer is hidden at very large map scales, so keep the extent
    # ~2 km wide: one pixel of 800 is then about 2.5 m.
    pad = 0.01
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "sr": 4326,
        "layers": "all",
        "tolerance": tolerance_px,
        "mapExtent": f"{lon - pad},{lat - pad},{lon + pad},{lat + pad}",
        "imageDisplay": "800,800,96",
        "returnGeometry": "true" if geometry else "false",
        "f": "json",
    }
    response = (session or requests).get(
        IDENTIFY_URL, params=params, timeout=timeout,
        headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    # An error body or a reply with no "results" list is a failure, never
    # "no parcel here".
    return checked_json(response, ("results",)).get("results") or []


M_PER_PX = 2.5


def distance_to_rings_m(rings, lon, lat):
    """Meters from a point to the nearest edge of a polygon (0 inside)."""
    if _contains(rings, lon, lat):
        return 0.0
    fx = 111_320 * math.cos(math.radians(lat))
    fy = 110_540
    best = float("inf")
    for ring in rings or []:
        points = [tuple(p[:2]) for p in ring]
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            ax, ay = (x1 - lon) * fx, (y1 - lat) * fy
            bx, by = (x2 - lon) * fx, (y2 - lat) * fy
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = 0.0 if not length else max(0.0, min(
                1.0, -(ax * dx + ay * dy) / length))
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def sample_points(rings, per_side=6, cap=12):
    """Up to `cap` (lat, lon) points spread evenly inside the tract, for
    checks that come from a raster map (one cell per point), so a result
    doesn't hinge on one spot, such as a highway cell at the frontage. Falls
    back to the interior point for a tract too small to hold a grid."""
    outer = rings[0]
    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    pts = []
    for i in range(per_side):
        for j in range(per_side):
            x = min(xs) + (max(xs) - min(xs)) * (i + 0.5) / per_side
            y = min(ys) + (max(ys) - min(ys)) * (j + 0.5) / per_side
            if _contains(rings, x, y):
                pts.append((y, x))
    if len(pts) > cap:
        step = len(pts) / cap
        pts = [pts[int(k * step)] for k in range(cap)]
    return pts or [interior_point(rings)]


def interior_point(rings):
    """A point inside the parcel: the centroid if it's inside, otherwise
    the inside grid point closest to it."""
    outer = rings[0]
    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    if _contains(rings, cx, cy):
        return cy, cx
    best = None
    steps = 25
    for i in range(1, steps):
        for j in range(1, steps):
            x = min(xs) + (max(xs) - min(xs)) * i / steps
            y = min(ys) + (max(ys) - min(ys)) * j / steps
            if _contains(rings, x, y):
                d = (x - cx) ** 2 + (y - cy) ** 2
                if best is None or d < best[0]:
                    best = (d, y, x)
    return (best[1], best[2]) if best else (cy, cx)


def _address_key(text):
    """'108 Jim Bowie Dr, Georgetown, TX' -> ('108', 'JIM')."""
    match = re.match(r"\s*(\d+[A-Z]?)\s+(?:[NSEW]\.?\s+)?([A-Z0-9]+)",
                     (text or "").upper())
    return (match.group(1), match.group(2)) if match else None


def _result(result, with_geometry, match, distance_m=0.0):
    summary = summarize(result.get("attributes"))
    summary["match"] = match
    summary["match_distance_m"] = round(distance_m)
    if with_geometry:
        summary["rings"] = (result.get("geometry") or {}).get("rings")
    return summary


ADDRESS_SEARCH_M = 250
NEAREST_M = 30


def identify_parcel(lat, lon, session=None, timeout=20,
                    with_geometry=False):
    """Parcel containing a point, as a privacy-safe summary. If no parcel
    contains it (a point on a road or a property line), the nearest parcel
    within NEAREST_M meters is used, flagged match='nearest'. None if
    nothing is that close. with_geometry adds the outline as 'rings'
    ([[lon, lat], ...] lists)."""
    results = _identify(lat, lon, int(NEAREST_M / M_PER_PX), session,
                        timeout)
    nearest = None
    for result in results:
        rings = (result.get("geometry") or {}).get("rings")
        distance = distance_to_rings_m(rings, lon, lat)
        if distance == 0:
            return _result(result, with_geometry, "contains")
        if distance <= NEAREST_M and (nearest is None
                                      or distance < nearest[0]):
            nearest = (distance, result)
    if nearest:
        return _result(nearest[1], with_geometry, "nearest", nearest[0])
    return None


def parcel_for_address(lat, lon, address, session=None, timeout=20):
    """The parcel whose situs (site) address matches a geocoded address,
    searched within ADDRESS_SEARCH_M meters of the geocoder's point (street
    geocoders place addresses on the road centerline, often well outside
    the lot). Returns (lat, lon) of a point inside it, or None."""
    key = _address_key(address)
    if not key:
        return None
    results = _identify(lat, lon, int(ADDRESS_SEARCH_M / M_PER_PX), session,
                        timeout)
    best = None
    for result in results:
        attrs = {k.upper(): v for k, v in
                 (result.get("attributes") or {}).items()}
        if _address_key(attrs.get("SITUS_ADDR")) != key:
            continue
        rings = (result.get("geometry") or {}).get("rings")
        if not rings:
            continue
        distance = distance_to_rings_m(rings, lon, lat)
        if best is None or distance < best[0]:
            best = (distance, rings)
    return interior_point(best[1]) if best else None
