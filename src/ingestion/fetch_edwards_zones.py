"""Download the TCEQ Edwards Aquifer Protection Program zones as GeoJSON.

The zones (recharge, transition, contributing, and contributing zone within
the transition zone) are the areas regulated under 30 TAC Chapter 213. The
layer is TCEQ's dataset, republished on ArcGIS Online; it was derived from
TCEQ's official printed maps, which remain the legal boundary.

Source layer:
  https://services.arcgis.com/KTcxiTD9dsQw4r7Z/ArcGIS/rest/services/
    WatersHandbook/FeatureServer/8
  ("Edwards Aquifer Recharge, Contributing, and Transition Zones",
   credit: Texas Commission on Environmental Quality)
TCEQ metadata: https://www.tceq.texas.gov/gis/metadata/edwards_met.html

Output: data/raw/external/tceq_edwards_zones/ (GeoJSON + manifest.json)
        data/processed/water_context/boundaries/edwards_zones.geojson

Run:
  python src/ingestion/fetch_edwards_zones.py
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import requests

LAYER = ("https://services.arcgis.com/KTcxiTD9dsQw4r7Z/ArcGIS/rest/services/"
         "WatersHandbook/FeatureServer/8")
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/tceq_edwards_zones"
PROCESSED = ROOT / "data/processed/water_context/boundaries/edwards_zones.geojson"


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    info = session.get(LAYER, params={"f": "json"}, timeout=60).json()
    response = session.get(f"{LAYER}/query", params={
        "where": "1=1", "outFields": "TYPE,CODE", "outSR": 4326,
        "f": "geojson"}, timeout=300)
    response.raise_for_status()
    data = response.json()
    features = data.get("features", [])
    if not features:
        raise SystemExit("No features returned")
    path = RAW / "tceq_edwards_zones.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection",
                                "features": features}))
    edited = (info.get("editingInfo") or {}).get("dataLastEditDate")
    (RAW / "manifest.json").write_text(json.dumps({
        "source_page": "https://www.tceq.texas.gov/gis/metadata/"
                       "edwards_met.html",
        "layer": LAYER,
        "credit": info.get("copyrightText"),
        "data_last_edited_utc": (
            datetime.fromtimestamp(edited / 1000, timezone.utc).isoformat()
            if edited else None),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(features),
        "zone_types": sorted({f["properties"].get("TYPE") for f in features}),
        "crs": "EPSG:4326 (outSR=4326)",
        "rule": "30 TAC Chapter 213 (Edwards Aquifer)",
    }, indent=2))
    PROCESSED.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, PROCESSED)
    print(f"Saved {len(features)} zone polygons to {PROCESSED}")


if __name__ == "__main__":
    main()
