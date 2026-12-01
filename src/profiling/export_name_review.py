import csv
import json
from pathlib import Path

validation_path = Path(
    "data/processed/water_well_crosswalk/"
    "matched_driller_name_validation_v2.csv"
)

tdlr_path = sorted(
    Path("data/raw").glob("tdlr_water_well_licenses_*.json")
)[-1]

with tdlr_path.open(encoding="utf-8") as f:
    records = json.load(f)["records"]

registry = {
    (r.get("license_number") or "").strip(): r
    for r in records
    if r.get("license_type") == "Water Well Driller/Pump Installer"
}

with validation_path.open(encoding="utf-8", newline="") as f:
    validation = list(csv.DictReader(f))

review = []

for row in validation:
    if row["name_category"] not in {
        "name_mismatch",
        "unparseable",
        "surname_match_given_name_variant",
        "given_name_match_surname_variant",
    }:
        continue

    record = registry[row["license_number"]]

    review.append({
        "license_number": row["license_number"],
        "reports": row["distinct_sdr_reports"],
        "name_category": row["name_category"],
        "tdlr_business_name": record.get("business_name", ""),
        "tdlr_owner_name": record.get("owner_name", ""),
        "sdr_best_name": row["best_sdr_name"],
        "sdr_name_variants": row["sdr_name_variants"],
    })

review.sort(
    key=lambda r: int(r["reports"]),
    reverse=True,
)

output = Path(
    "data/processed/water_well_crosswalk/"
    "name_review_queue.csv"
)

with output.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(review[0].keys()))
    writer.writeheader()
    writer.writerows(review)

print(f"Review records: {len(review)}")
print(f"Reports represented: {sum(int(r['reports']) for r in review):,}")
print(f"Saved: {output}")

print("\nLargest review cases:")
for row in review[:15]:
    print(
        f"\n{row['license_number']} | {row['reports']} reports"
        f"\n  TDLR business: {row['tdlr_business_name']}"
        f"\n  TDLR owner:    {row['tdlr_owner_name']}"
        f"\n  SDR:           {row['sdr_best_name']}"
        f"\n  Variants:      {row['sdr_name_variants']}"
    )
