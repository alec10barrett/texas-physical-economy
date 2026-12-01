
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_URL = (
    "https://services2.twdb.texas.gov/server/rest/services/"
    "Public/WellReports/FeatureServer/0/query"
)

RAW_DIR = Path("data/raw")
BATCH_SIZE = 500


def get_json(session, params, retries=3):
    for attempt in range(retries):
        response = session.get(BASE_URL, params=params, timeout=120)
        response.raise_for_status()
        data = response.json()

        if "error" not in data:
            return data

        if attempt == retries - 1:
            raise RuntimeError(f"ArcGIS error: {data['error']}")

        time.sleep(2 ** attempt)

    raise RuntimeError("Request failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit",
        type=int,
        default=5000,
        help="Maximum records to download; use 0 for all records",
    )
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = RAW_DIR / f"twdb_well_reports_{timestamp}.jsonl"
    partial = output.with_suffix(".jsonl.partial")

    session = requests.Session()
    session.headers.update({"User-Agent": "TexasPhysicalEconomyObservatory/0.1"})

    print("Retrieving source object IDs...")
    id_data = get_json(session, {
        "where": "1=1",
        "returnIdsOnly": "true",
        "f": "json",
    })

    object_ids = id_data["objectIds"]
    object_ids.sort()

    total_available = len(object_ids)
    if args.limit:
        object_ids = object_ids[:args.limit]

    print(f"Available source records: {total_available:,}")
    print(f"Records selected: {len(object_ids):,}")
    print(f"Output: {output}")

    downloaded = 0

    with partial.open("w", encoding="utf-8") as f:
        for start in range(0, len(object_ids), BATCH_SIZE):
            batch = object_ids[start:start + BATCH_SIZE]

            data = get_json(session, {
                "objectIds": ",".join(map(str, batch)),
                "outFields": "*",
                "returnGeometry": "true",
                "f": "json",
            })

            features = data.get("features", [])

            if len(features) != len(batch):
                print(
                    f"WARNING: requested {len(batch)} IDs, "
                    f"received {len(features)} features"
                )

            for feature in features:
                record = {
                    "source": "TWDB Submitted Driller Well Reports",
                    "source_object_id": feature["attributes"].get("ObjectId"),
                    "retrieved_at": timestamp,
                    "attributes": feature["attributes"],
                    "geometry": feature.get("geometry"),
                }
                f.write(json.dumps(record) + "\n")

            downloaded += len(features)

            if downloaded % 5000 < BATCH_SIZE:
                print(f"Downloaded {downloaded:,} records")

    partial.replace(output)

    manifest = {
        "source": BASE_URL,
        "retrieved_at": timestamp,
        "total_source_object_ids": total_available,
        "requested_records": len(object_ids),
        "downloaded_records": downloaded,
        "batch_size": BATCH_SIZE,
        "output_file": str(output),
    }

    manifest_path = RAW_DIR / f"twdb_well_reports_{timestamp}.manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    print("\nIngestion complete.")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
