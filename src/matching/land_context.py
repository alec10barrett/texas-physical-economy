"""Live lookups for the land-buyer checks: road frontage, city limits and
ETJ, electric provider, critical habitat, and wildfire hazard.

Every function takes a point (and the tract outline when there is one),
calls one public ArcGIS service with a timeout, and returns plain dicts.
Callers cache results and turn failures into "not checked" states.

Sources (all public, no key):
  TxDOT Roadways (all public roads incl. county roads and city streets)
    https://services.arcgis.com/KTcxiTD9dsQw4r7Z/arcgis/rest/services/
      TxDOT_Roadways/FeatureServer/0
  TxDOT City Boundaries
    https://services.arcgis.com/KTcxiTD9dsQw4r7Z/arcgis/rest/services/
      TxDOT_City_Boundaries/FeatureServer/0
  PUC of Texas certified electric service areas (CCN), "unofficial" GIS
  layers for co-ops, investor-owned and municipal utilities (the official
  maps are county mylars on file at the PUC)
    https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/services/
      COOP_DIST/FeatureServer/310, IOU/FeatureServer/300,
      MUNI/FeatureServer/320
  HIFLD Electric Retail Service Territories (EIA-861 based; PNNL host),
  only when the PUC layers return nothing: its shapes are often whole
  counties.
    https://eedgis.pnnl.gov/arcgis/rest/services/Hosted/
      Electric_Service_Territories/FeatureServer/0
  USFWS Final Critical Habitat
    https://services.arcgis.com/QVENGdaPbd4LUkLV/arcgis/rest/services/
      USFWS_Critical_Habitat/FeatureServer/0
  USDA Forest Service Wildfire Hazard Potential 2023 (classified, 270 m)
    https://imagery.geoplatform.gov/iipp/rest/services/Fire_Aviation/
      USFS_EDW_RMRS_WildfireHazardPotentialClassified/ImageServer
"""

import json
import math
import re
import time
from pathlib import Path

import requests

from matching.parcels import distance_to_rings_m, sample_points
from matching.service_guard import (BadServiceReply, checked_json,
                                    require_layer_nonempty)

from http_identity import USER_AGENT  # noqa: E402
ROADS = ("https://services.arcgis.com/KTcxiTD9dsQw4r7Z/arcgis/rest/services/"
         "TxDOT_Roadways/FeatureServer/0")
CITIES = ("https://services.arcgis.com/KTcxiTD9dsQw4r7Z/arcgis/rest/services/"
          "TxDOT_City_Boundaries/FeatureServer/0")
PUC_ELECTRIC = {
    "cooperative": ("https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/"
                    "rest/services/COOP_DIST/FeatureServer/310"),
    "investor-owned": ("https://services6.arcgis.com/N6Lzvtb46cpxThhu/"
                       "arcgis/rest/services/IOU/FeatureServer/300"),
    "municipal": ("https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/"
                  "rest/services/MUNI/FeatureServer/320"),
}
NHD_WATERBODY = ("https://hydro.nationalmap.gov/arcgis/rest/services/nhd/"
                 "MapServer/12")
NHD_AREA = "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer/9"
# NHD feature types that are open water a house can't stand on: lake/pond,
# reservoir, estuary (waterbody layer); stream/river area (area layer).
# Swamp/marsh, playas and ice masses are deliberately not listed.
NHD_OPEN_WATER = {390: "lake or pond", 436: "reservoir", 493: "estuary",
                  460: "river or stream"}
OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
OSM_TIMEOUT_S = 10
OSM_USER_AGENT = "texas-land-check/1.0 (land buyer due-diligence tool)"
# OpenStreetMap highway values that carry vehicles. Footpaths, cycleways,
# steps and planned roads are left out. "track" is a ranch or farm road.
OSM_ROAD_KINDS = ("motorway|trunk|primary|secondary|tertiary|unclassified|"
                  "residential|service|track|living_street|road|"
                  "motorway_link|trunk_link|primary_link|secondary_link|"
                  "tertiary_link")
ELECTRIC = ("https://eedgis.pnnl.gov/arcgis/rest/services/Hosted/"
            "Electric_Service_Territories/FeatureServer/0")
HABITAT = ("https://services.arcgis.com/QVENGdaPbd4LUkLV/arcgis/rest/"
           "services/USFWS_Critical_Habitat/FeatureServer/0")
WILDFIRE = ("https://imagery.geoplatform.gov/iipp/rest/services/"
            "Fire_Aviation/USFS_EDW_RMRS_WildfireHazardPotentialClassified/"
            "ImageServer")

# A parcel line usually sits at the edge of the road right-of-way, so the
# road centerline is 10-30 m away for county roads and streets.
FRONTAGE_M = 30
# TxDOT republishes the road layer monthly, and mid-reload it can hold a
# fraction of its roads (2026-12-02: 57,000 segments, 6,271 in Harris).
# A half-empty layer would read as "possibly landlocked", so the road
# check refuses to answer when the layer has fewer than this share of the
# most segments we've seen. Assumption, not a published figure.
ROAD_LAYER_MIN_SHARE = 0.8
ROAD_LAYER_GROWTH = 0.02
ROAD_LAYER_CHECK_S = 3600
ROAD_LAYER_STATE = (Path(__file__).resolve().parents[2]
                    / "data/processed/land_context/road_layer.json")
_road_layer = {"checked": 0.0, "count": None, "ok": True}


class RoadMapIncomplete(RuntimeError):
    """TxDOT's road layer looks partly loaded; don't trust a "no road"."""
ROAD_SEARCH_M = 1500
# Tex. Loc. Gov't Code §42.021: ETJ reach by city population.
ETJ_MILES = [(100_000, 5.0), (50_000, 3.5), (25_000, 2.0), (5_000, 1.0),
             (0, 0.5)]
WHP_CLASSES = {1: "very low", 2: "low", 3: "moderate", 4: "high",
               5: "very high", 6: "non-burnable", 7: "water"}


def _query(url, params, timeout, retries=2):
    for attempt in range(retries + 1):
        try:
            response = requests.post(f"{url}/query", data={**params,
                                                           "f": "json"},
                                     timeout=timeout,
                                     headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            return checked_json(response, ("features", "count"))
        except (requests.RequestException, ValueError):
            if attempt == retries:
                raise
            time.sleep(1.5 * (attempt + 1))


def _geometry(lat, lon, rings):
    if rings:
        return {"geometry": json.dumps({"rings": rings,
                                        "spatialReference": {"wkid": 4326}}),
                "geometryType": "esriGeometryPolygon", "inSR": 4326}
    return {"geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint",
            "inSR": 4326}


def _segment_distance_m(px, py, ax, ay, bx, by, lat):
    fx = 111_320 * math.cos(math.radians(lat))
    fy = 110_540
    ax, ay = (ax - px) * fx, (ay - py) * fy
    bx, by = (bx - px) * fx, (by - py) * fy
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if not length else max(0.0, min(1.0, -(ax * dx + ay * dy)
                                            / length))
    return math.hypot(ax + t * dx, ay + t * dy)


def _distance_to_paths_m(paths, lat, lon, rings=None):
    """Meters from the tract (its outline, or the point) to a polyline."""
    best = float("inf")
    for path in paths:
        for (ax, ay), (bx, by) in zip(path, path[1:]):
            if rings:
                # distance from the road vertices to the outline is a good
                # approximation at these scales
                for x, y in ((ax, ay), (bx, by)):
                    best = min(best, distance_to_rings_m(rings, x, y))
            else:
                best = min(best, _segment_distance_m(lon, lat, ax, ay, bx, by,
                                                     lat))
    return best


MAX_ROADS = 40

# What the road layer's route prefix (RTE_PRFX) means, used only to name a
# road whose map label is a bare number ("27"). Anything not listed is not
# guessed.
ROUTE_WORDS = {"IH": "Interstate", "US": "US Highway", "SH": "State Highway",
               "FM": "Farm-to-Market Road", "RM": "Ranch Road",
               "SL": "State Loop", "CR": "County Road"}
GENERIC_ROAD = "a mapped road"
NO_NAME = {"", "UNKNOWN", "UNNAMED", "NONE", "NULL", "N/A"}


def road_label(attrs):
    """A buyer-readable name for one road segment, or GENERIC_ROAD when the
    map doesn't support a name. A bare number is named only when the
    route prefix says what kind of road it is ("Highway 27" would be a
    guess; "State Highway 27" is what the prefix says). Codes such as "SE
    1000" are shown as written, never title-cased into something else."""
    label = str(attrs.get("MAP_LBL") or "").strip()
    if not label or label.upper() in NO_NAME:
        label = str(attrs.get("RTE_NM") or "").strip()
        # A bare route code like "CR02000265-KG" isn't a name.
        if not label or re.fullmatch(r"[A-Z]{1,3}\d{5,}[-\w]*", label):
            return GENERIC_ROAD
    if label.upper() in NO_NAME:
        return GENERIC_ROAD
    if label.isdigit():
        word = ROUTE_WORDS.get(str(attrs.get("RTE_PRFX") or "").upper())
        return f"{word} {label}" if word else GENERIC_ROAD
    if re.fullmatch(r"[A-Za-z]{1,3}\s?\d+[A-Za-z]?", label):
        return f"{GENERIC_ROAD} ({label.upper()})"
    return label.title()


def _path_to_tract_m(paths, lat, lon, rings):
    """Meters between a road and the tract: road vertices to the outline,
    and outline vertices to the road segments (so a straight road running
    beside a lot line, with vertices far apart, still measures close)."""
    best = _distance_to_paths_m(paths, lat, lon, rings)
    if rings:
        for ring in rings:
            for x, y in ring:
                for path in paths:
                    for (ax, ay), (bx, by) in zip(path, path[1:]):
                        best = min(best, _segment_distance_m(
                            x, y, ax, ay, bx, by, y))
    return best


def road_layer_trusted(timeout=20):
    """Whether TxDOT's road layer looks complete. Counts its segments and
    judges them (road_layer_ok) at most once an hour, and reuses that
    verdict in between, so a reload caught once stays caught for the
    hour instead of each later lookup comparing the count with itself."""
    now = time.time()
    if _road_layer["count"] is None or \
            now - _road_layer["checked"] > ROAD_LAYER_CHECK_S:
        data = _query(ROADS, {"where": "1=1", "returnCountOnly": "true"},
                      timeout)
        count = int(data["count"])
        _road_layer.update(checked=now, count=count,
                           ok=road_layer_ok(count))
    return _road_layer["ok"]


def road_layer_ok(count, state_path=ROAD_LAYER_STATE):
    """False while the layer looks partly loaded: well below the most
    segments seen before, or still growing since the last check (TxDOT
    loads a republished layer over hours; a finished one doesn't grow
    2% between checks). Updates the stored state.
    With no history yet, trusts the layer."""
    try:
        state = json.loads(Path(state_path).read_text())
    except (OSError, ValueError):
        state = {}
    seen, last = state.get("max_count", 0), state.get("last_count")
    growing = last is not None and count > last * (1 + ROAD_LAYER_GROWTH)
    try:
        Path(state_path).parent.mkdir(parents=True, exist_ok=True)
        Path(state_path).write_text(json.dumps(
            {"max_count": max(seen, count), "last_count": count}))
    except OSError:
        pass
    return not growing and count >= ROAD_LAYER_MIN_SHARE * seen


def _osm_roads(lat, lon, rings, search_m, timeout):
    """Roads near the tract from OpenStreetMap (volunteer-mapped; includes
    many ranch, subdivision and private roads that TxDOT's map leaves out):
    [(meters_to_tract, name, paths, flags)], nearest first. Raises on a
    failed lookup so the caller can say OSM wasn't consulted."""
    # A slow mirror shouldn't hold up the whole road check.
    timeout = min(timeout, OSM_TIMEOUT_S)
    query = (f"[out:json][timeout:{int(timeout)}];way(around:{search_m},"
             f"{lat},{lon})[\"highway\"~\"^({OSM_ROAD_KINDS})$\"];"
             "out tags geom 150;")
    last = None
    # The public Overpass servers are often at capacity (HTTP 502/429);
    # try each mirror, the first twice, with a short pause.
    for url in OVERPASS + OVERPASS[:1]:
        try:
            response = requests.post(
                url, data={"data": query}, timeout=timeout + 3,
                headers={"User-Agent": OSM_USER_AGENT})
            response.raise_for_status()
            data = checked_json(response, ("elements",))
            break
        except (requests.RequestException, ValueError) as exc:
            last = exc
            time.sleep(2)
    else:
        raise last
    roads = []
    for way in data["elements"]:
        geom = way.get("geometry") or []
        if len(geom) < 2:
            continue
        paths = [[[pt["lon"], pt["lat"]] for pt in geom]]
        tags = way.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name and tags.get("ref"):
            name = tags["ref"].split(";")[0].strip()
        private = (tags.get("access") in ("private", "no", "permit")
                   or tags.get("motor_vehicle") in ("private", "no"))
        roads.append((_path_to_tract_m(paths, lat, lon, rings),
                      name or GENERIC_ROAD, paths,
                      {"private": private,
                       "track": tags.get("highway") == "track"}))
    roads.sort(key=lambda r: r[0])
    return roads


def osm_fallback(result, lat, lon, rings, timeout):
    """Add what OpenStreetMap shows to a TxDOT result that found no road at
    the tract. It never turns a "no road" into a "road": it records
    "osm_fronts" (roads within the frontage distance, with private/track
    flags) so the card can say "check" with a better reason, and it adds
    the OSM lines to "named_paths" so driveway length is measured to the
    nearest real road. A failed lookup leaves the TxDOT answer as it was
    and sets "osm_error"."""
    try:
        roads = _osm_roads(lat, lon, rings, ROAD_SEARCH_M, timeout)
    except (requests.RequestException, ValueError) as exc:
        return {**result, "osm_error": str(exc)[:120]}
    fronts = [r for r in roads if r[0] <= FRONTAGE_M][:6]
    named = list(result["named_paths"]) + [
        (name, paths) for _, name, paths, _ in roads[:MAX_ROADS]]
    out = {**result, "named_paths": named, "osm_checked": True}
    if fronts:
        out["osm_fronts"] = [
            {"name": name, **flags} for _, name, _, flags in fronts]
    if roads:
        d, name, _, flags = roads[0]
        out["osm_nearest"] = {"name": name, "m": d, **flags}
    return out


def road_access(lat, lon, rings=None, timeout=20):
    """Public roads touching the tract, else the nearest one. Frontage is
    the map server's own 30 m buffer test. Also returns the nearby road
    lines ("named_paths": [(name, paths)], paths as [[lon, lat], ...]) so
    the driveway to the best building spot can be measured."""
    base = {**_geometry(lat, lon, rings),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "MAP_LBL,RTE_NM,RTE_PRFX", "outSR": 4326,
            "units": "esriSRUnit_Meter"}
    near = _query(ROADS, {**base, "distance": FRONTAGE_M,
                          "returnGeometry": "false"}, timeout)
    fronting = sorted({road_label(f["attributes"])
                       for f in near.get("features", [])})
    wider = _query(ROADS, {**base, "distance": ROAD_SEARCH_M,
                           "returnGeometry": "true"}, timeout)
    roads = []
    for feature in wider.get("features", []):
        paths = (feature.get("geometry") or {}).get("paths") or []
        if not paths:
            continue
        name = road_label(feature["attributes"])
        roads.append((_path_to_tract_m(paths, lat, lon, rings), name, paths))
    roads.sort(key=lambda r: r[0])
    roads = roads[:MAX_ROADS]
    result = {"named_paths": [(name, paths) for _, name, paths in roads],
              "search_m": ROAD_SEARCH_M}
    if fronting:
        return {**result, "fronts_road": True, "roads": fronting[:4],
                "nearest_m": 0.0}
    # A "no frontage" answer is only as good as the layer: refuse it while
    # TxDOT is mid-reload. (Raised, so callers don't cache it.)
    if not road_layer_trusted(timeout):
        raise RoadMapIncomplete(
            "TxDOT's road map is being updated and looks incomplete, so "
            "road access wasn't checked. Try again later.")
    result = {**result, "fronts_road": False,
              "roads": [roads[0][1]] if roads else [],
              "nearest_m": roads[0][0] if roads else None}
    return osm_fallback(result, lat, lon, rings, timeout)


def water_body(lat, lon, timeout=20):
    """Whether the point is in open water, from the USGS National
    Hydrography Dataset (lakes, ponds, reservoirs, estuaries and wide
    rivers). Returns {"in_water": bool, "name", "kind"}. A point is in
    water only when it falls inside a mapped polygon; shoreline error of
    a few tens of meters is possible, so callers act on this only for a
    point with no parcel."""
    point = {"geometry": f"{lon},{lat}", "geometryType":
             "esriGeometryPoint", "inSR": 4326,
             "spatialRel": "esriSpatialRelIntersects",
             "outFields": "GNIS_NAME,FTYPE", "returnGeometry": "false"}
    for url in (NHD_WATERBODY, NHD_AREA):
        data = _query(url, point, timeout)
        for feature in data.get("features", []):
            attrs = feature["attributes"]
            kind = NHD_OPEN_WATER.get(attrs.get("FTYPE"))
            if kind:
                return {"in_water": True, "kind": kind,
                        "name": (attrs.get("GNIS_NAME") or "").strip()
                        or None}
    return {"in_water": False}


def etj_miles(population):
    for floor, miles in ETJ_MILES:
        if (population or 0) >= floor:
            return miles
    return 0.5


def city_status(lat, lon, timeout=20):
    """Inside city limits, probably in a city's ETJ, or neither."""
    base = {**_geometry(lat, lon, None),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "CITY_NM,POP2020", "outSR": 4326}
    inside = _query(CITIES, {**base, "returnGeometry": "false"}, timeout)
    if inside.get("features"):
        attrs = inside["features"][0]["attributes"]
        return {"inside_city": attrs.get("CITY_NM"), "etj_city": None}
    # "Outside every city" is only believable if the layer holds cities.
    require_layer_nonempty(CITIES, "TxDOT's city layer", timeout)
    nearby = _query(CITIES, {**base, "distance": 5,
                             "units": "esriSRUnit_StatuteMile",
                             "returnGeometry": "true"}, timeout)
    candidates = []
    for feature in nearby.get("features", []):
        attrs = feature["attributes"]
        rings = (feature.get("geometry") or {}).get("rings")
        if not rings:
            continue
        miles = distance_to_rings_m(rings, lon, lat) / 1609.34
        reach = etj_miles(attrs.get("POP2020"))
        candidates.append((miles, reach, attrs.get("CITY_NM"),
                           attrs.get("POP2020")))
    within = sorted(c for c in candidates if c[0] <= c[1])
    nearest = min(candidates) if candidates else None
    return {"inside_city": None,
            "etj_city": within[0][2] if within else None,
            "etj_reach_mi": within[0][1] if within else None,
            "city_distance_mi": (within[0][0] if within else
                                 nearest[0] if nearest else None),
            "nearest_city": nearest[2] if nearest else None}


PLACE_SUFFIX = re.compile(r"[\s,]+(tx|tex|texas)\.?$", re.IGNORECASE)
PLACE_PREFIX = re.compile(r"^(near|outside|around|city of|town of)\s+",
                          re.IGNORECASE)


def place_name(text):
    """'near Dripping Springs, TX' -> 'Dripping Springs'. None when the text
    can't be a bare place name (digits mean a street address)."""
    name = " ".join((text or "").split())
    name = PLACE_SUFFIX.sub("", name)
    name = PLACE_PREFIX.sub("", name).strip(" ,.")
    if (not name or len(name) > 60 or re.search(r"\d", name)
            or not re.fullmatch(r"[A-Za-z .'\-]+", name)):
        return None
    return name


def city_center(name, timeout=10):
    """A Texas city or town by name (TxDOT City Boundaries, incorporated
    places only): {"name", "lat", "lon", "population"} for the matching
    city's polygon center, the most populous one if several match, or
    None."""
    where = "UPPER(CITY_NM) = '{}'".format(name.upper().replace("'", "''"))
    data = _query(CITIES, {"where": where,
                           "outFields": "CITY_NM,POP2020",
                           "returnGeometry": "false",
                           "returnCentroid": "true", "outSR": 4326},
                  timeout, retries=1)
    found = [(f["attributes"].get("POP2020") or 0, f["attributes"],
              f.get("centroid") or {})
             for f in data.get("features", [])]
    found = [row for row in found if "x" in row[2] and "y" in row[2]]
    if not found:
        return None
    _, attrs, centroid = max(found, key=lambda row: row[0])
    return {"name": attrs.get("CITY_NM") or name, "lat": centroid["y"],
            "lon": centroid["x"], "population": attrs.get("POP2020")}


HIFLD_TYPES = {"COOPERATIVE": "cooperative",
               "INVESTOR OWNED": "investor-owned",
               "MUNICIPAL": "municipal", "MUNICIPAL MKTG AUTHORITY":
               "municipal", "POLITICAL SUBDIVISION": "municipal"}


def _puc_electric(lat, lon, timeout):
    """(providers, layers that failed) from the PUC layers; raises only if
    every layer fails."""
    providers, failures = [], 0
    for kind, url in PUC_ELECTRIC.items():
        try:
            data = _query(url, {**_geometry(lat, lon, None),
                                "spatialRel": "esriSpatialRelIntersects",
                                "outFields": "COMPANY_NAME,COMPANY_WEBSITE,"
                                             "MAIN_PHONE,INDEPENDENT_SYSTEM_"
                                             "OPERATOR_REGIONAL_TRANSMISSION_"
                                             "ORGANIZATION,DATA_SOURCE_DATE",
                                "returnGeometry": "false"}, timeout)
        except (requests.RequestException, ValueError):
            failures += 1
            continue
        for feature in data.get("features", []):
            a = feature["attributes"]
            providers.append({
                "name": a.get("COMPANY_NAME"), "type": kind,
                "phone": a.get("MAIN_PHONE"),
                "website": a.get("COMPANY_WEBSITE"),
                "grid": "/".join(
                    part.strip() for part in
                    (a.get("INDEPENDENT_SYSTEM_OPERATOR_REGIONAL_"
                           "TRANSMISSION_ORGANIZATION") or "").split(",")
                    if part.strip()) or None,
                "source": "puc"})
    if failures == len(PUC_ELECTRIC):
        raise requests.RequestException("PUC electric layers failed")
    if not providers and not failures:
        # Nothing mapped here is only believable if the layers hold data.
        for url in PUC_ELECTRIC.values():
            require_layer_nonempty(url, "the PUC electric layer", timeout)
    return providers, failures


def electric_provider(lat, lon, timeout=20):
    """Electric utilities certified to serve the point (PUC service areas),
    or HIFLD territories when the PUC layers have nothing here. Each:
    name, type (cooperative / investor-owned / municipal), phone, website,
    grid (ERCOT, SPP, MISO, WECC; PUC only), source ('puc' or 'hifld')."""
    providers, failures = _puc_electric(lat, lon, timeout)
    if providers:
        if failures:
            # One layer (co-ops, investor-owned or city utilities) didn't
            # answer, so this list may be missing a provider.
            for provider in providers:
                provider["partial"] = True
        return providers
    data = _query(ELECTRIC, {**_geometry(lat, lon, None),
                             "spatialRel": "esriSpatialRelIntersects",
                             "outFields": "name,type,telephone,website,"
                                          "sourcedate",
                             "returnGeometry": "false"}, timeout)
    for feature in data.get("features", []):
        a = feature["attributes"]
        providers.append({"name": a.get("name"),
                          "type": HIFLD_TYPES.get((a.get("type") or "")
                                                  .upper(), "other"),
                          "phone": a.get("telephone"),
                          "website": a.get("website"), "grid": None,
                          "source": "hifld"})
    if not providers:
        if failures:  # a PUC layer failed and HIFLD has nothing: unknown
            raise requests.RequestException(
                "a PUC electric layer failed and the fallback map is empty")
        require_layer_nonempty(ELECTRIC, "the HIFLD electric layer",
                               timeout)
    return providers


def critical_habitat(lat, lon, rings=None, miles=1.0, timeout=20):
    base = {**_geometry(lat, lon, rings),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "comname,sciname,listing_status,unitname",
            "returnGeometry": "false"}
    on = _query(HABITAT, base, timeout)
    near = _query(HABITAT, {**base, "distance": miles,
                            "units": "esriSRUnit_StatuteMile"}, timeout)

    def names(data):
        return sorted({f["attributes"].get("comname")
                       for f in data.get("features", [])
                       if f["attributes"].get("comname")})
    if not on.get("features") and not near.get("features"):
        require_layer_nonempty(HABITAT, "the critical habitat layer",
                               timeout)
    on_names = names(on)
    return {"on_tract": on_names,
            "nearby": [n for n in names(near) if n not in on_names],
            "miles": miles}


def _wildfire_point(lat, lon, timeout):
    """The hazard class code at one point, or None where the map has no
    value."""
    response = requests.get(f"{WILDFIRE}/identify", params={
        "geometry": json.dumps({"x": lon, "y": lat,
                                "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryPoint", "returnGeometry": "false",
        "returnCatalogItems": "false", "f": "json"},
        timeout=timeout, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    # An error body or a reply with no "value" is a failure; a "value" of
    # NoData is the map saying it has no rating here.
    data = checked_json(response, ("value",))
    try:
        return int(float(data["value"]))
    except (TypeError, ValueError):
        return None


def _retry(fn, tries=2, delay=1.0):
    """Call fn(); on any failure wait and try again, so one slow answer
    from a public service isn't shown to a buyer as a failed check."""
    for attempt in range(tries):
        try:
            return fn()
        except Exception:  # noqa: BLE001 - the last failure is re-raised
            if attempt == tries - 1:
                raise
            time.sleep(delay * (attempt + 1))


def _wildfire_samples(points, timeout):
    """Hazard class codes for many (lat, lon) points in one request to the
    map's getSamples call (None where it has no value). The map's cells are
    270 m, so one request for the whole tract replaces a request per point."""
    response = requests.get(f"{WILDFIRE}/getSamples", params={
        "geometry": json.dumps({"points": [[x, y] for y, x in points],
                                "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryMultipoint",
        "returnFirstValueOnly": "true", "f": "json"},
        timeout=timeout, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    data = checked_json(response, ("samples",))
    codes = []
    for sample in data["samples"]:
        try:
            codes.append(int(float(sample["value"])))
        except (TypeError, ValueError, KeyError):
            codes.append(None)
    return codes


# A hazard class counts for the tract when at least this share of the
# mapped burnable sample points fall in it (assumption, not a published
# figure): one stray cell doesn't set the rating, but a real patch does.
WILDFIRE_MIN_SHARE = 0.2


def wildfire_hazard(lat, lon, rings=None, timeout=20):
    """Wildfire hazard for a tract: the map is sampled at points spread
    across the tract (just the point without an outline), so a road cell
    ("non-burnable") at the frontage can't stand for 50 acres of woodland.
    Returns {"class", "label", "shares", "samples"}: class is the highest
    burnable class covering at least WILDFIRE_MIN_SHARE of the burnable
    sample points; shares maps each class label to its share of all
    sample points. None when the map has no value anywhere. One request
    for all points, retried once; if that still fails, each point is asked
    for separately."""
    points = (sample_points(rings) if rings else [(lat, lon)])
    try:
        codes = _retry(lambda: _wildfire_samples(points, timeout))
    except requests.Timeout:
        # A service this slow won't answer a dozen single-point requests
        # any faster; fail now so the check isn't held up for minutes.
        raise
    except Exception:  # noqa: BLE001 - fall back to one request per point
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(len(points), 6)) as pool:
            futures = [pool.submit(_retry, lambda y=y, x=x: _wildfire_point(
                y, x, timeout)) for y, x in points]
            codes, errors = [], []
            for future in futures:
                try:
                    codes.append(future.result())
                except Exception as error:  # noqa: BLE001
                    errors.append(error)
        if not codes:
            raise errors[0]  # every sample failed: the lookup failed
    codes = [c for c in codes if c is not None]
    if not codes:
        return None
    shares = {}
    for code in codes:
        label = WHP_CLASSES.get(code, "unknown")
        shares[label] = shares.get(label, 0) + 1 / len(codes)
    burnable = [c for c in codes if 1 <= c <= 5]
    if burnable:
        code = max(c for c in set(burnable)
                   if burnable.count(c) / len(burnable) >= WILDFIRE_MIN_SHARE)
    else:
        code = max(set(codes), key=codes.count)
    return {"class": code, "label": WHP_CLASSES.get(code),
            "shares": shares, "samples": len(codes)}


CENSUS_GEOGRAPHIES = ("https://geocoding.geo.census.gov/geocoder/geographies/"
                      "coordinates")


def census_block(lat, lon, timeout=20):
    """2020 census block GEOID (15 digits) for a point, from the free
    Census geocoder; None if the point isn't in a block."""
    response = requests.get(CENSUS_GEOGRAPHIES, params={
        "x": lon, "y": lat, "benchmark": "Public_AR_Current",
        "vintage": "Census2020_Current", "format": "json"},
        timeout=timeout, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    data = checked_json(response, ("result",))
    blocks = ((data.get("result") or {}).get("geographies", {})
              .get("Census Blocks") or [])
    return blocks[0]["GEOID"] if blocks else None


def _census_geographies(lat, lon, timeout, retries=2):
    """The Census geocoder's geographies for a point (counties, incorporated
    places), or raises. A reply with no geographies is a failure, never "no
    county here"."""
    last = None
    for attempt in range(retries + 1):
        try:
            response = requests.get(CENSUS_GEOGRAPHIES, params={
                "x": lon, "y": lat, "benchmark": "Public_AR_Current",
                "vintage": "Current_Current", "format": "json"},
                timeout=timeout, headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            data = checked_json(response, ("result",))
            geos = (data.get("result") or {}).get("geographies") or {}
            if not geos.get("Counties"):
                raise BadServiceReply("the Census geocoder returned no "
                                      "county for this point")
            return geos
        except (requests.RequestException, ValueError) as exc:
            last = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    raise last


def _offset(lat, lon, north_m, east_m):
    return (lat + north_m / 110_540,
            lon + east_m / (111_320 * math.cos(math.radians(lat))))


def census_geo(lat, lon, near_m=300, timeout=15):
    """County and incorporated place at a point from the Census geocoder
    (the host the app already uses for address search and census blocks),
    plus the county on the far side of any county line within near_m
    meters: the county at points near_m north, south, east and west. Any
    call that fails raises, so a missing answer is never read as "same
    county" or "no city".

    {"county", "county_fips", "place" (None if unincorporated),
     "other_county" (None when all four probes agree), "near_m"}"""
    from concurrent.futures import ThreadPoolExecutor
    base = _census_geographies(lat, lon, timeout)
    county = base["Counties"][0]
    places = base.get("Incorporated Places") or []
    probes = [_offset(lat, lon, dn, de) for dn, de in
              ((near_m, 0), (-near_m, 0), (0, near_m), (0, -near_m))]
    with ThreadPoolExecutor(max_workers=4) as pool:
        probed = list(pool.map(
            lambda pt: _census_geographies(pt[0], pt[1], timeout), probes))
    other = next((g["Counties"][0].get("BASENAME") for g in probed
                  if g["Counties"][0].get("GEOID") != county.get("GEOID")),
                 None)
    return {"county": county.get("BASENAME"),
            "county_fips": county.get("GEOID"),
            "place": places[0].get("BASENAME") if places else None,
            "other_county": other, "near_m": near_m}
