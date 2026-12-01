import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

csv.field_size_limit(10_000_000)

ROOT = Path(".")
SDR_PATH = ROOT / "SDRDownload/SDRDownload/WellData.txt"

tdlr_files = sorted(
    (ROOT / "data/raw").glob("tdlr_water_well_licenses_*.json")
)
if not tdlr_files:
    raise FileNotFoundError("No TDLR water-well license extract found.")

TDLR_PATH = tdlr_files[-1]

OUT = ROOT / "data/processed/water_well_crosswalk"
OUT.mkdir(parents=True, exist_ok=True)

PRIMARY = "Water Well Driller/Pump Installer"
APPRENTICE = "Water Well Driller/Pump Installer Apprentice"

def norm(value):
    """Conservative identifier normalization; preserve leading zeros."""
    return (value or "").strip().upper()

def valid_identifier(value):
    return value not in {
        "", "UNKNOWN", "N/A", "NA", "NONE", "NULL", "0"
    }

def add_value(target, value):
    value = (value or "").strip()
    if value:
        target.add(value)

# ------------------------------------------------------------
# Load TDLR registry
# ------------------------------------------------------------
with TDLR_PATH.open(encoding="utf-8") as f:
    tdlr = json.load(f)["records"]

registry = {}
for record in tdlr:
    license_type = record.get("license_type")
    if license_type not in (PRIMARY, APPRENTICE):
        continue

    number = norm(record.get("license_number"))
    if not valid_identifier(number):
        continue

    key = (license_type, number)
    if key in registry:
        raise RuntimeError(f"Duplicate TDLR key: {key}")

    registry[key] = record

# ------------------------------------------------------------
# Aggregate SDR reports by license role and identifier
# ------------------------------------------------------------
stats = defaultdict(lambda: {
    "report_ids": set(),
    "driller_names": set(),
    "companies": set(),
    "counties": set(),
    "start_dates": set(),
    "end_dates": set(),
})

sdr_identifier_counts = defaultdict(int)
sdr_rows = 0
missing_report_ids = 0
invalid_primary_ids = 0
invalid_apprentice_ids = 0

with SDR_PATH.open(
    "r", encoding="cp1252", newline=""
) as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        sdr_rows += 1

        report_id = norm(row.get("WellReportTrackingNumber"))
        if not report_id:
            missing_report_ids += 1
            continue

        roles = [
            (
                PRIMARY,
                norm(row.get("LicenseNumber")),
                "primary",
            ),
            (
                APPRENTICE,
                norm(row.get("ApprenticeRegistrationNumber")),
                "apprentice",
            ),
        ]

        for license_type, number, role in roles:
            if not valid_identifier(number):
                if role == "primary":
                    invalid_primary_ids += 1
                else:
                    invalid_apprentice_ids += 1
                continue

            key = (license_type, number)
            sdr_identifier_counts[key] += 1

            item = stats[key]
            item["report_ids"].add(report_id)

            add_value(item["driller_names"], row.get("DrillerName"))
            add_value(item["companies"], row.get("CompanyName"))
            add_value(item["counties"], row.get("County"))
            add_value(item["start_dates"], row.get("DrillingStartDate"))
            add_value(item["end_dates"], row.get("DrillingEndDate"))

# ------------------------------------------------------------
# Crosswalk: one row per TDLR primary/apprentice license
# ------------------------------------------------------------
crosswalk_rows = []

for key, record in registry.items():
    license_type, number = key
    item = stats.get(key, {
        "report_ids": set(),
        "driller_names": set(),
        "companies": set(),
        "counties": set(),
        "start_dates": set(),
        "end_dates": set(),
    })

    crosswalk_rows.append({
        "license_type": license_type,
        "license_number": number,
        "tdlr_name": record.get("business_name") or record.get("owner_name") or "",
        "license_subtype": record.get("license_subtype") or "",
        "expiration_date": record.get("license_expiration_date_mmddccyy") or "",
        "business_county": record.get("business_county") or "",
        "sdr_report_count": len(item["report_ids"]),
        "sdr_distinct_driller_names": len(item["driller_names"]),
        "sdr_distinct_companies": len(item["companies"]),
        "sdr_distinct_counties": len(item["counties"]),
        "sdr_first_drilling_date": min(item["start_dates"], default=""),
        "sdr_last_drilling_date": max(item["end_dates"], default=""),
        "sdr_driller_names": " | ".join(sorted(item["driller_names"])),
        "sdr_companies": " | ".join(sorted(item["companies"])),
        "sdr_counties": " | ".join(sorted(item["counties"])),
        "match_status": (
            "matched" if item["report_ids"] else "no_sdr_match"
        ),
    })

crosswalk_path = OUT / "tdlr_sdr_license_crosswalk.csv"

fieldnames = list(crosswalk_rows[0].keys())
with crosswalk_path.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(crosswalk_rows)

# ------------------------------------------------------------
# SDR identifiers not found in the corresponding TDLR category
# ------------------------------------------------------------
unmatched = []

for key, row_count in sorted(sdr_identifier_counts.items()):
    if key not in registry:
        license_type, number = key
        unmatched.append({
            "license_type": license_type,
            "sdr_identifier": number,
            "sdr_source_rows": row_count,
            "sdr_distinct_reports": len(stats[key]["report_ids"]),
            "sdr_driller_names": " | ".join(
                sorted(stats[key]["driller_names"])
            ),
            "sdr_companies": " | ".join(
                sorted(stats[key]["companies"])
            ),
        })

unmatched_path = OUT / "unmatched_sdr_license_identifiers.csv"

with unmatched_path.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(unmatched[0].keys()))
    writer.writeheader()
    writer.writerows(unmatched)

# ------------------------------------------------------------
# Summary
# ------------------------------------------------------------
summary = {}

for license_type in (PRIMARY, APPRENTICE):
    registry_keys = [
        key for key in registry if key[0] == license_type
    ]
    matched_keys = [
        key for key in registry_keys
        if stats.get(key, {}).get("report_ids")
    ]
    matched_reports = set()

    for key in matched_keys:
        matched_reports.update(stats[key]["report_ids"])

    unmatched_keys = [
        key for key in sdr_identifier_counts
        if key[0] == license_type and key not in registry
    ]

    summary[license_type] = {
        "tdlr_license_count": len(registry_keys),
        "tdlr_licenses_with_sdr_reports": len(matched_keys),
        "tdlr_licenses_without_sdr_reports": (
            len(registry_keys) - len(matched_keys)
        ),
        "unique_sdr_reports_linked_to_matched_licenses": len(matched_reports),
        "unmatched_sdr_identifiers": len(unmatched_keys),
        "unmatched_sdr_source_rows": sum(
            sdr_identifier_counts[key] for key in unmatched_keys
        ),
    }

metadata = {
    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    "tdlr_source": str(TDLR_PATH),
    "sdr_source": str(SDR_PATH),
    "sdr_well_data_rows": sdr_rows,
    "sdr_rows_missing_report_id": missing_report_ids,
    "invalid_primary_license_values": invalid_primary_ids,
    "invalid_apprentice_registration_values": invalid_apprentice_ids,
    "summary_by_role": summary,
    "crosswalk_rows": len(crosswalk_rows),
    "unmatched_identifier_rows": len(unmatched),
}

summary_path = OUT / "crosswalk_summary.json"
summary_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

print("=" * 65)
print("TDLR ↔ TWDB SDR CROSSWALK")
print("=" * 65)
print(f"SDR source rows: {sdr_rows:,}")
print(f"TDLR registry records: {len(registry):,}")
print(f"Crosswalk rows: {len(crosswalk_rows):,}")
print(f"Unmatched SDR identifiers: {len(unmatched):,}")

for role, values in summary.items():
    print(f"\n{role}")
    for name, value in values.items():
        print(f"  {name}: {value:,}")

print("\nData quality")
print(f"  Missing SDR report IDs: {missing_report_ids:,}")
print(f"  Invalid primary license values: {invalid_primary_ids:,}")
print(f"  Invalid apprentice registration values: {invalid_apprentice_ids:,}")

print("\nOutput files")
print(f"  {crosswalk_path}")
print(f"  {unmatched_path}")
print(f"  {summary_path}")
