"""Helper for choosing tracts: for each "lat,lon" given (or a JSON file of
{id: [lat, lon]}) print the parcel match, acres, county, Census county and
place, and optionally the distance to the nearest county line.

  python tests/accuracy/preflight.py cands.json [--line]
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src/visualization"),
                str(Path(__file__).parent)]

import independent  # noqa: E402
from matching import parcels  # noqa: E402


def one(item):
    name, (lat, lon) = item
    try:
        p = parcels.identify_parcel(lat, lon, timeout=25)
    except Exception as exc:  # noqa: BLE001
        p = {"error": str(exc)[:80]}
    c = independent.census(lat, lon)
    out = {"id": name, "lat": lat, "lon": lon,
           "parcel": (p or {}).get("match"),
           "acres": (p or {}).get("acres"),
           "pcounty": (p or {}).get("county"),
           "use": (p or {}).get("land_use"),
           "impv": (p or {}).get("improvement_value"),
           "census_county": c.get("county"), "place": c.get("place")}
    if "--line" in sys.argv and c.get("county"):
        d, other = independent.county_line_distance(lat, lon, c["county"])
        out["line_m"], out["other"] = d, other
    if "--city" in sys.argv:
        try:
            from matching import land_context as lc
            cs = lc.city_status(lat, lon, timeout=25)
            out["app_city"] = cs.get("inside_city")
            out["app_etj"] = cs.get("etj_city")
        except Exception as exc:  # noqa: BLE001
            out["city_err"] = str(exc)[:60]
        try:
            import edwards
            out["edwards"] = edwards.zones_at(lat, lon)
        except Exception as exc:  # noqa: BLE001
            out["edwards_err"] = str(exc)[:60]
    return out


if __name__ == "__main__":
    cands = json.loads(Path(sys.argv[1]).read_text())
    with ThreadPoolExecutor(4) as ex:
        for row in ex.map(one, cands.items()):
            print(json.dumps(row), flush=True)
