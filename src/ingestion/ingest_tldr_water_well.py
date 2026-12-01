cat > src/ingestion/ingest_tdlr_water_well.py <<'PY'
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

DATASET_ID = "7358-krk7"
API_URL = f"https://data.texas.gov/resource/{DATASET_ID}.json"

LICENSE_TYPES = [
    "Water Well Driller/Pump Installer",
    "Water Well Driller/Pump Installer Apprentice",
    "Water Well Driller/Pump Installer CE Provider",
]

# Keep only fields useful for the first crosswalk.
FIELDS = [
    "license_type",
    "license_number",
    "license_subtype",
    "license_expiration_date_mmddccyy",
    "business_name",
    "owner_name",
    "business_county",
    "mailing_address_county",
    "continuing_education_flag",
    "business_mailing",
]

OUTPUT_DIR = Path("data/raw")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

session = requests.Session()
session.headers.update({"User-Agent": "TexasPhysicalEconomyObservatory/0.1"})

where = "license_type in (" + ", ".join(
    "'" + value.replace("'", "''") + "'" for value in LICENSE_TYPES
) + ")"

# First establish the expected population.
count_response = session.get(
    API_URL,
    params={"$select": "count(*) as total", "$where": where},
    timeout=60,
)
count_response.raise_for_status()
expected_count = int(count_response.json()[0]["total"])

print(f"Expected matching records: {expected_count:,}")

# Retrieve the full population in pages.
records = []
limit = 5000
offset = 0

while True:
    params = {
        "$select": ",".join(FIELDS),
        "$where": where,
        "$order": ":id",
        "$limit": limit,
        "$offset": offset,
    }

    response = session.get(API_URL, params=params, timeout=90)
    response.raise_for_status()
    batch = response.json()

    records.extend(batch)
    print(f"Retrieved {len(records):,} / {expected_count:,}")

    if len(batch) < limit:
        break

    offset += limit

if len(records) != expected_count:
    raise RuntimeError(
        f"Count mismatch: expected {expected_count}, retrieved {len(records)}. "
        "Do not treat this extract as complete."
    )

timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
output_path = OUTPUT_DIR / f"tdlr_water_well_licenses_{timestamp}.json"

payload = {
    "_metadata": {
        "source": "TDLR All Licenses",
        "dataset_id": DATASET_ID,
        "license_types": LICENSE_TYPES,
        "expected_count": expected_count,
        "retrieved_count": len(records),
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "fields": FIELDS,
    },
    "records": records,
}

with output_path.open("w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=2)

print(f"\nSaved: {output_path}")

print("\nRecord counts by category:")
for license_type, count in Counter(
    r.get("license_type") for r in records
).most_common():
    print(f"  {license_type}: {count:,}")

# Check duplicate license identifiers within each category.
keys = Counter(
    (
        (r.get("license_type") or "").strip(),
        (r.get("license_number") or "").strip(),
    )
    for r in records
)

duplicates = [(key, count) for key, count in keys.items() if count > 1]

print(f"\nDuplicate (license type, license number) groups: {len(duplicates)}")
for key, count in duplicates[:20]:
    print(f"  {key}: {count} records")

print("\nSample driller records:")
for r in records:
    if r.get("license_type") == "Water Well Driller/Pump Installer":
        print(json.dumps(r, indent=2, ensure_ascii=False))
        break
