"""Download the boundary layers the Land check overlays, as GeoJSON:

  gcd             TWDB groundwater conservation districts
  major_aquifers  TWDB major aquifers
  minor_aquifers  TWDB minor aquifers
  puc_water_ccn   PUC water utility service areas (CCN)

  python src/ingestion/fetch_boundary_layers.py            # all four
  python src/ingestion/fetch_boundary_layers.py gcd        # one

Each layer is an ArcGIS layer queried in pages (where=1=1, WGS84). A layer
is replaced only after the whole download parses, has geometry, and hasn't
lost more than 20% of its features compared with the copy it replaces.
The manifest (retrieved_utc, record_count, layer_url) sits beside each
file under data/raw/external/<folder>/.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "data/raw/external"
UA = {"User-Agent": "texas-land-check-pipeline"}
TWDB = ("https://services.twdb.texas.gov/arcgis/rest/services/Base/"
        "BaseLayerQueryService/MapServer")

LAYERS = {
    "gcd": {"folder": "twdb_gcd", "file": "twdb_gcd_boundaries.geojson",
            "url": f"{TWDB}/5", "page": 50, "name": "GCD",
            "source_page": "https://www.twdb.texas.gov/mapping/gisdata.asp"},
    "major_aquifers": {
        "folder": "twdb_major_aquifers", "file": "twdb_major_aquifers.geojson",
        "url": f"{TWDB}/1", "page": 50, "name": "Major Aquifers",
        "source_page": "https://www.twdb.texas.gov/mapping/gisdata.asp"},
    "minor_aquifers": {
        "folder": "twdb_minor_aquifers", "file": "twdb_minor_aquifers.geojson",
        "url": f"{TWDB}/2", "page": 100, "name": "Minor Aquifers",
        "source_page": "https://www.twdb.texas.gov/mapping/gisdata.asp"},
    "puc_water_ccn": {
        "folder": "puc_water_ccn",
        "file": "puc_water_ccn_service_areas.geojson",
        "url": ("https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/"
                "services/Water_CCN_Service_Areas/FeatureServer/210"),
        "page": 500, "name": "Water CCN Service Areas",
        "source_page": "https://www.puc.texas.gov/industry/water/utilities/"
                       "gis.aspx"},
}
MAX_LOSS = 0.20


def get(url, params, attempts=4):
    last = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, params=params, headers=UA,
                                    timeout=180)
            response.raise_for_status()
            data = response.json()
            if "error" in data:
                raise RuntimeError(str(data["error"])[:200])
            return data
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last = exc
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"request failed: {last}")


def fetch_features(cfg):
    total = get(f"{cfg['url']}/query", {"where": "1=1", "returnCountOnly":
                                          "true", "f": "json"})["count"]
    features, offset = [], 0
    while offset < total:
        params = {"where": "1=1", "outFields": "*", "outSR": 4326,
                  "f": "geojson", "resultOffset": offset,
                  "resultRecordCount": cfg["page"]}
        if "FeatureServer" in cfg["url"]:
            params["orderByFields"] = "OBJECTID"   # stable paging
        page = get(f"{cfg['url']}/query", params)
        batch = page.get("features", [])
        if not batch:
            break
        features += batch
        offset += len(batch)
    if len(features) != total:
        raise RuntimeError(f"expected {total} features, got "
                           f"{len(features)}")
    return features


def previous_count(folder):
    try:
        return json.loads((EXT / folder / "manifest.json").read_text()
                          ).get("record_count")
    except (OSError, ValueError):
        return None


def update(key):
    cfg = LAYERS[key]
    features = fetch_features(cfg)
    nulls = sum(1 for f in features if not f.get("geometry"))
    if nulls:
        raise RuntimeError(f"{nulls} features have no geometry")
    before = previous_count(cfg["folder"])
    if before and len(features) < before * (1 - MAX_LOSS):
        raise RuntimeError(f"{len(features)} features, down from {before}; "
                           "not replacing the saved layer")
    folder = EXT / cfg["folder"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / cfg["file"]
    tmp = target.with_suffix(".geojson.tmp")
    tmp.write_text(json.dumps({"type": "FeatureCollection",
                               "features": features}))
    tmp.replace(target)
    manifest_path = folder / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError):
        manifest = {}
    manifest.update({
        "source_page": cfg["source_page"], "layer_url": cfg["url"],
        "layer_name": cfg["name"], "file": cfg["file"],
        "query": f"where=1=1&outFields=*&outSR=4326&f=geojson, paged with "
                 f"resultOffset/resultRecordCount={cfg['page']}",
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(features), "null_geometry_count": 0,
        "file_size_bytes": target.stat().st_size,
        "downloaded_by": "src/ingestion/fetch_boundary_layers.py"})
    manifest_path.write_text(json.dumps(manifest, indent=2))
    print(f"{key}: {len(features):,} features -> {target}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("layers", nargs="*", metavar="LAYER",
                        help="one or more of: " + ", ".join(sorted(LAYERS)))
    args = parser.parse_args(argv)
    unknown = [k for k in args.layers if k not in LAYERS]
    if unknown:
        parser.error(f"unknown layer(s): {unknown}")
    failed = []
    for key in args.layers or sorted(LAYERS):
        try:
            update(key)
        except (RuntimeError, OSError) as exc:
            failed.append(f"{key}: {exc}")
            print(f"{key}: FAILED: {exc}")
    if failed:
        sys.exit("; ".join(failed))


if __name__ == "__main__":
    main()
