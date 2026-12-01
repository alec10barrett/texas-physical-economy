"""Download TWDB public water system (PWS) retail service areas as GeoJSON.

These boundaries come from the Texas Water Service Boundary Viewer and
cover city-owned utilities as well as private ones, unlike PUC CCNs (which
cities don't need inside their limits).

Source layer:
  https://services.twdb.texas.gov/arcgis/rest/services/PWS/
    Public_Water_Service_Areas_Grid/FeatureServer/0  (SERVICEAREAS)

Output: data/raw/external/twdb_pws_service_areas/
          twdb_pws_service_areas.geojson + manifest.json

Run:
  python src/ingestion/fetch_water_service_areas.py
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

LAYER = ("https://services.twdb.texas.gov/arcgis/rest/services/PWS/"
         "Public_Water_Service_Areas_Grid/FeatureServer/0")
PAGE = 500
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/raw/external/twdb_pws_service_areas"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    features, offset, queries = [], 0, []
    while True:
        params = {
            "where": "1=1", "outFields": "*", "outSR": 4326,
            "f": "geojson", "resultOffset": offset,
            "resultRecordCount": PAGE, "orderByFields": "ObjectId",
        }
        for attempt in range(4):
            try:
                response = session.get(f"{LAYER}/query", params=params,
                                       timeout=300)
                response.raise_for_status()
                page = response.json()
                break
            except (requests.RequestException, ValueError):
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        queries.append(response.url)
        batch = page.get("features", [])
        features.extend(batch)
        print(f"offset {offset:,}: {len(batch)}")
        if len(batch) < PAGE:
            break
        offset += PAGE
    path = OUT / "twdb_pws_service_areas.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection",
                                "features": features}))
    (OUT / "manifest.json").write_text(json.dumps({
        "source_page": "https://www3.twdb.texas.gov/apps/"
                       "WaterServiceBoundaries/Home/Overview",
        "layer": LAYER,
        "queries": queries[:3] + (["…"] if len(queries) > 3 else []),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(features),
        "crs": "EPSG:4326 (outSR=4326)",
        "note": "Retail water service boundaries as provided by water "
                "system representatives to TWDB.",
    }, indent=2))
    print(f"Saved {len(features):,} service areas to {path}")


if __name__ == "__main__":
    main()
