"""Canaries for the live services the Land check calls on every request.

A service can be up and still wrong (TxDOT's road layer served half its
roads while it reloaded), so these check content, not just reachability,
using a known raw-land tract near Burnet. Each check returns
(name, ok, detail). Run: python src/pipeline/cli.py health
"""

import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KNOWN = (30.76, -98.27)     # 53 acres of raw land, fronts a county road
UA = {"User-Agent": "texas-land-check-pipeline"}


def _get_json(url, **params):
    params.setdefault("f", "json")
    response = requests.get(url, params=params, headers=UA, timeout=45)
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise RuntimeError(str(data["error"])[:120])
    return data


def txdot_roads():
    from matching import land_context as lc
    if not lc.road_layer_trusted():
        return False, "layer looks partly loaded (TxDOT is republishing)"
    road = lc.road_access(*KNOWN, rings=None, timeout=45)
    return (bool(road["fronts_road"]) or road["nearest_m"] is not None,
            f"{lc._road_layer['count']:,} segments; roads near the test "
            f"point: {road['roads'] or 'none'}")


def txdot_cities():
    from matching import land_context as lc
    city = lc.city_status(30.7587, -98.2281, timeout=45)
    return city is not None, f"Burnet lookup returned {city and list(city)[:2]}"


def puc_electric():
    from matching import land_context as lc
    providers = lc.electric_provider(*KNOWN, timeout=45)
    return bool(providers), (f"{len(providers or [])} provider(s)"
                             f"{': ' + providers[0]['name'] if providers else ''}")


def txgio_parcels():
    from matching import parcels
    found = parcels.identify_parcel(*KNOWN, timeout=45)
    parcel = (found or {}).get("parcel") or found or {}
    return bool(parcel), f"parcel {parcel.get('parcel_id')}"


def fema_flood():
    data = _get_json("https://hazards.fema.gov/arcgis/rest/services/public/"
                     "NFHL/MapServer/28")
    return "name" in data, data.get("name", "?")


def rrc_oil_gas():
    from matching import oilgas
    data = _get_json(oilgas.LAYER)
    return "name" in data, data.get("name", "?")


def nrcs_soils():
    response = requests.post(
        "https://SDMDataAccess.sc.egov.usda.gov/Tabular/post.rest",
        json={"query": "SELECT TOP 1 mukey FROM mapunit", "format":
              "JSON"}, headers=UA, timeout=60)
    response.raise_for_status()
    return bool(response.json().get("Table")), "soil survey query answered"


def usgs_elevation():
    data = _get_json("https://elevation.nationalmap.gov/arcgis/rest/services/"
                     "3DEPElevation/ImageServer")
    return "name" in data or "serviceDataType" in data, "3DEP ImageServer up"


def census_geocoder():
    response = requests.get(
        "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress",
        params={"address": "1200 County Road 140, Burnet, TX",
                "benchmark": "Public_AR_Current", "format": "json"},
        headers=UA, timeout=45)
    response.raise_for_status()
    return "result" in response.json(), "geocoder answered"


def twdb_well_reports():
    data = _get_json("https://services2.twdb.texas.gov/server/rest/services/"
                     "Public/WellReports/FeatureServer/0/query",
                     where="1=1", returnCountOnly="true")
    return data["count"] > 600_000, f"{data['count']:,} reports"


CHECKS = [txdot_roads, txdot_cities, puc_electric, txgio_parcels, fema_flood,
          rrc_oil_gas, nrcs_soils, usgs_elevation, census_geocoder,
          twdb_well_reports]


def run_all(checks=None):
    results = []
    for check in checks or CHECKS:
        started = time.time()
        try:
            ok, detail = check()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {str(exc)[:100]}"
        results.append((check.__name__, bool(ok),
                        f"{detail} ({time.time() - started:.1f}s)"))
    return results
