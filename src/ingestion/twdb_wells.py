import json
from datetime import datetime, timezone
from pathlib import Path

import requests

LAYER_URL = (
    "https://services.twdb.texas.gov/arcgis/rest/services/"
    "Public/WellReports/FeatureServer/0"
)
RAW_DIR = Path("data/raw")


def fetch_twdb_wells(max_records: int | None = None, page_size: int = 2000) -> list[Path]:
    """Download submitted driller well-report features in paginated JSON snapshots.

    The service documents a maximum record count of 2,000. Each page is saved
    separately so an interrupted statewide pull does not discard prior pages.
    """
    if page_size < 1 or page_size > 2000:
        raise ValueError("page_size must be between 1 and 2000")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    meta_response = session.get(LAYER_URL, params={"f": "pjson"}, timeout=60)
    meta_response.raise_for_status()
    layer_meta = meta_response.json()

    if "error" in layer_meta:
        raise RuntimeError(layer_meta["error"])

    fields = [field["name"] for field in layer_meta.get("fields", [])]
    object_id_field = layer_meta.get("objectIdField", "OBJECTID")
    retrieved_at = datetime.now(timezone.utc)
    stamp = retrieved_at.strftime("%Y%m%dT%H%M%SZ")
    outputs = []
    offset = 0
    total = None

    while True:
        params = {
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            "resultOffset": offset,
            "resultRecordCount": page_size,
            "orderByFields": f"{object_id_field} ASC",
            "f": "json",
        }
        response = session.get(f"{LAYER_URL}/query", params=params, timeout=120)
        response.raise_for_status()
        payload = response.json()

        if "error" in payload:
            raise RuntimeError(payload["error"])

        features = payload.get("features", [])
        if total is None:
            total = payload.get("exceededTransferLimit")
        if not features:
            break

        snapshot = {
            "_metadata": {
                "source": "TWDB Submitted Driller Well Reports",
                "service_url": LAYER_URL,
                "retrieved_at_utc": retrieved_at.isoformat(),
                "page_offset": offset,
                "page_size": page_size,
                "record_count": len(features),
                "object_id_field": object_id_field,
                "available_fields": fields,
                "service_exceeded_transfer_limit": payload.get("exceededTransferLimit"),
            },
            "features": features,
        }
        output = RAW_DIR / f"twdb_well_reports_{stamp}_offset{offset}.json"
        output.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        outputs.append(output)

        offset += len(features)
        if max_records is not None and offset >= max_records:
            break
        if len(features) < page_size:
            break

    return outputs
