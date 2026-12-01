"""Parcel lookups (TxGIO StratMap Land Parcels) and privacy-safe summaries.

The parcel service returns owner names and mailing addresses. Those are
reduced here to an owner *type* and never stored or shown, following the
project rule against republishing personal details.
"""

import re

import requests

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
        "improvement_value": _number(attrs.get("imp_value")),
        "year_built": int(year_built) if year_built and year_built > 1800
        else None,
        "appraisal_district": attrs.get("source"),
        "county": (attrs.get("county") or "").strip().title() or None,
        "tax_year": attrs.get("tax_year"),
    }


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


def identify_parcel(lat, lon, session=None, timeout=20,
                    with_geometry=False):
    """Parcel containing a point, as a privacy-safe summary (None if no
    parcel contains it). with_geometry adds the outline as 'rings'
    ([[lon, lat], ...] lists)."""
    session = session or requests
    # The layer is hidden at very large map scales, so keep the extent
    # ~2 km wide; tolerance 2 px of 800 is then about 5 m.
    pad = 0.01
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "sr": 4326,
        "layers": "all",
        "tolerance": 2,
        "mapExtent": f"{lon - pad},{lat - pad},{lon + pad},{lat + pad}",
        "imageDisplay": "800,800,96",
        "returnGeometry": "true",
        "f": "json",
    }
    response = session.get(IDENTIFY_URL, params=params, timeout=timeout,
                           headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    for result in response.json().get("results") or []:
        rings = (result.get("geometry") or {}).get("rings")
        if _contains(rings, lon, lat):
            summary = summarize(result.get("attributes"))
            if with_geometry:
                summary["rings"] = rings
            return summary
    return None
