
import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

# ------------------------------------------------------------
# PATHS
# ------------------------------------------------------------

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twdb_raw import latest_complete_wells_jsonl  # noqa: E402

SPATIAL_SOURCE = latest_complete_wells_jsonl()

SDR_SOURCE = Path(
    "SDRDownload/SDRDownload/WellData.txt"
)

OUTPUT_DIR = Path("data/processed/map/business")

REPORT_LINKS = OUTPUT_DIR / "report_business_links.csv"
COMPANY_SPATIAL = OUTPUT_DIR / "company_spatial_activity.csv"
DRILLER_SPATIAL = OUTPUT_DIR / "driller_company_spatial_activity.csv"
COMPANY_COUNTY_YEAR = OUTPUT_DIR / "company_county_year_activity.csv"
DUPLICATE_AUDIT = OUTPUT_DIR / "sdr_duplicate_tracking_ids.csv"
SUMMARY = OUTPUT_DIR / "spatial_business_link_summary.json"

# ------------------------------------------------------------
# GEOGRAPHIC RULES
# Mirror build_spatial_activity.py exactly.
# ------------------------------------------------------------

GRID_SIZE = 0.05

TX_BOUNDS = {
    "min_lat": 25.0,
    "max_lat": 37.0,
    "min_lon": -107.0,
    "max_lon": -93.0,
}


def get_year(value):
    if value in (None, ""):
        return None

    try:
        timestamp = float(value) / 1000
        return datetime.fromtimestamp(
            timestamp,
            tz=timezone.utc
        ).year
    except (
        ValueError,
        TypeError,
        OverflowError,
        OSError
    ):
        return None


def grid_center(value):
    return round(
        (math.floor(value / GRID_SIZE) + 0.5) * GRID_SIZE,
        4
    )


def clean(value):
    if value is None:
        return ""
    return str(value).strip()


def in_texas_bounds(lat, lon):
    return (
        TX_BOUNDS["min_lat"] <= lat <= TX_BOUNDS["max_lat"]
        and TX_BOUNDS["min_lon"] <= lon <= TX_BOUNDS["max_lon"]
    )


def write_csv(path, rows, fieldnames):
    with path.open(
        "w",
        encoding="utf-8",
        newline=""
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=fieldnames,
            extrasaction="ignore"
        )
        writer.writeheader()
        writer.writerows(rows)


# ------------------------------------------------------------
# PREPARE
# ------------------------------------------------------------

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

csv.field_size_limit(10_000_000)

print("=" * 70)
print("BUILDING SPATIAL BUSINESS LINKS")
print("=" * 70)

# ------------------------------------------------------------
# 1. LOAD SDR REPORTS
#
# Retain only fields needed for business attribution.
# Do not copy personal addresses or telephone numbers.
# ------------------------------------------------------------

print("\nReading SDR WellData...")

sdr_by_report = defaultdict(list)

sdr_rows = 0
sdr_missing_ids = 0

with SDR_SOURCE.open(
    "r",
    encoding="cp1252",
    newline=""
) as f:

    reader = csv.DictReader(f, delimiter="|")

    required = {
        "WellReportTrackingNumber",
        "CompanyName",
        "DrillerName",
        "LicenseNumber",
    }

    missing_columns = required - set(reader.fieldnames or [])

    if missing_columns:
        raise ValueError(
            f"Missing required SDR columns: {missing_columns}"
        )

    for row_number, row in enumerate(reader, start=2):

        sdr_rows += 1

        report_id = clean(
            row.get("WellReportTrackingNumber")
        )

        if not report_id:
            sdr_missing_ids += 1
            continue

        sdr_record = {
            "sdr_row_number": row_number,
            "company_name": clean(row.get("CompanyName")),
            "driller_name": clean(row.get("DrillerName")),
            "license_number": clean(row.get("LicenseNumber")),
            "apprentice_registration_number": clean(
                row.get("ApprenticeRegistrationNumber")
            ),
            "drilling_start_date": clean(
                row.get("DrillingStartDate")
            ),
            "drilling_end_date": clean(
                row.get("DrillingEndDate")
            ),
            "date_submitted": clean(row.get("DateSubmitted")),
            "county_sdr": clean(row.get("County")),
            "proposed_use_sdr": clean(row.get("ProposedUse")),
        }

        sdr_by_report[report_id].append(sdr_record)

print("SDR rows:", f"{sdr_rows:,}")
print("SDR unique report IDs:", f"{len(sdr_by_report):,}")
print("SDR rows missing report ID:", f"{sdr_missing_ids:,}")

duplicate_ids = {
    report_id: records
    for report_id, records in sdr_by_report.items()
    if len(records) > 1
}

print("Duplicate SDR report IDs:", f"{len(duplicate_ids):,}")

# ------------------------------------------------------------
# 2. WRITE DUPLICATE AUDIT
# ------------------------------------------------------------

duplicate_audit_rows = []

for report_id, records in sorted(duplicate_ids.items()):

    for record in records:

        duplicate_audit_rows.append({
            "report_id": report_id,
            "sdr_match_count": len(records),
            **record,
        })

write_csv(
    DUPLICATE_AUDIT,
    duplicate_audit_rows,
    [
        "report_id",
        "sdr_match_count",
        "sdr_row_number",
        "company_name",
        "driller_name",
        "license_number",
        "apprentice_registration_number",
        "drilling_start_date",
        "drilling_end_date",
        "date_submitted",
        "county_sdr",
        "proposed_use_sdr",
    ]
)

# ------------------------------------------------------------
# 3. JOIN SPATIAL RECORDS TO SDR
# ------------------------------------------------------------

print("\nReading spatial records and joining...")

report_link_rows = []

company_counts = defaultdict(int)
driller_company_counts = defaultdict(int)
county_year_counts = defaultdict(int)

spatial_rows = 0
spatial_missing_ids = 0
spatial_duplicate_ids = 0

spatial_seen_ids = set()

matched_rows = 0
resolved_duplicate_rows = 0
ambiguous_rows = 0
unmatched_rows = 0

map_eligible_rows = 0
outside_texas_rows = 0
invalid_coordinate_rows = 0
invalid_year_rows = 0

matched_with_company = 0
matched_without_company = 0
attribution_eligible_rows = 0

forbidden_attribution_ids = set(duplicate_ids)

with SPATIAL_SOURCE.open(
    "r",
    encoding="utf-8"
) as f:

    for line_number, line in enumerate(f, start=1):

        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue

        spatial_rows += 1

        attrs = record.get("attributes") or {}
        geometry = record.get("geometry") or {}

        report_id = clean(
            attrs.get("WellReportTrackingNumber")
        )

        if not report_id:
            spatial_missing_ids += 1

        spatial_duplicate = (
            bool(report_id) and report_id in spatial_seen_ids
        )

        if report_id:
            if spatial_duplicate:
                spatial_duplicate_ids += 1
            else:
                spatial_seen_ids.add(report_id)

        # Coordinates
        try:
            lon = float(geometry.get("x"))
            lat = float(geometry.get("y"))
        except (TypeError, ValueError):
            lon = None
            lat = None

        coordinates_valid = (
            lat is not None
            and lon is not None
            and math.isfinite(lat)
            and math.isfinite(lon)
        )

        inside_texas = (
            coordinates_valid
            and in_texas_bounds(lat, lon)
        )

        if not coordinates_valid:
            invalid_coordinate_rows += 1
        elif not inside_texas:
            outside_texas_rows += 1

        # Year
        year = get_year(
            attrs.get("DateOfWellCompletion")
        )

        if year is None:
            invalid_year_rows += 1

        # Same geographic grid as existing map
        cell_lat = (
            grid_center(lat)
            if inside_texas else None
        )

        cell_lon = (
            grid_center(lon)
            if inside_texas else None
        )

        map_eligible = (
            inside_texas
            and year is not None
        )

        if map_eligible:
            map_eligible_rows += 1

        # SDR match
        sdr_matches = (
            sdr_by_report.get(report_id, [])
            if report_id else []
        )

        match_count = len(sdr_matches)

        company_name = ""
        driller_name = ""
        license_number = ""

        drilling_start_date = ""
        drilling_end_date = ""
        date_submitted = ""

        sdr = None

        if not report_id:
            match_status = "missing_spatial_report_id"

        elif spatial_duplicate:
            match_status = "duplicate_spatial_report_id"

        elif match_count == 0:
            match_status = "no_sdr_match"
            unmatched_rows += 1

        elif match_count > 1:
            identity_fields = [
                "company_name",
                "driller_name",
                "license_number",
                "apprentice_registration_number",
                "drilling_start_date",
                "drilling_end_date",
                "date_submitted",
                "county_sdr",
                "proposed_use_sdr",
            ]

            signatures = {
                tuple(record[field] for field in identity_fields)
                for record in sdr_matches
            }

            if len(signatures) == 1:
                match_status = "matched_duplicate_identity_consistent"
                matched_rows += 1
                resolved_duplicate_rows += 1
                sdr = sdr_matches[0]
            else:
                match_status = "ambiguous_duplicate_sdr_id"
                ambiguous_rows += 1

        else:
            match_status = "matched"
            matched_rows += 1
            sdr = sdr_matches[0]

        if sdr is not None:
            company_name = sdr["company_name"]
            driller_name = sdr["driller_name"]
            license_number = sdr["license_number"]

            drilling_start_date = sdr["drilling_start_date"]
            drilling_end_date = sdr["drilling_end_date"]
            date_submitted = sdr["date_submitted"]

            if company_name:
                matched_with_company += 1
            else:
                matched_without_company += 1

        # Keep all source records in report-level output.
        link_row = {
            "source_object_id": attrs.get("ObjectId"),
            "report_id": report_id,
            "latitude": lat,
            "longitude": lon,
            "grid_latitude": cell_lat,
            "grid_longitude": cell_lon,
            "county": clean(attrs.get("County")).upper(),
            "year": year,
            "proposed_use": clean(
                attrs.get("ProposedUse")
            ) or "Unknown",
            "well_type": clean(attrs.get("WellType")),
            "location_error": attrs.get("LocationError"),
            "map_eligible": map_eligible,
            "spatial_duplicate": spatial_duplicate,
            "sdr_match_count": match_count,
            "match_status": match_status,
            "company_name": company_name,
            "driller_name": driller_name,
            "license_number": license_number,
            "drilling_start_date": drilling_start_date,
            "drilling_end_date": drilling_end_date,
            "date_submitted": date_submitted,
        }

        report_link_rows.append(link_row)

        # ----------------------------------------------------
        # 4. BUILD BUSINESS AGGREGATES
        #
        # Only uniquely matched, geographically eligible,
        # non-duplicate spatial records with company names.
        # ----------------------------------------------------

        if (
            match_status not in {
                "matched",
                "matched_duplicate_identity_consistent",
            }
            or not map_eligible
            or spatial_duplicate
            or not company_name
        ):
            continue

        attribution_eligible_rows += 1

        county = link_row["county"] or "UNKNOWN"
        proposed_use = link_row["proposed_use"]

        company_key = (
            cell_lat,
            cell_lon,
            county,
            year,
            proposed_use,
            company_name,
        )

        company_counts[company_key] += 1

        driller_key = (
            cell_lat,
            cell_lon,
            county,
            year,
            proposed_use,
            company_name,
            driller_name,
            license_number,
        )

        driller_company_counts[driller_key] += 1

        county_year_key = (
            county,
            year,
            company_name,
        )

        county_year_counts[county_year_key] += 1

        if spatial_rows % 100_000 == 0:
            print(
                f"Processed {spatial_rows:,} spatial records..."
            )

# ------------------------------------------------------------
# 5. WRITE REPORT-LEVEL OUTPUT
# ------------------------------------------------------------

report_fields = [
    "source_object_id",
    "report_id",
    "latitude",
    "longitude",
    "grid_latitude",
    "grid_longitude",
    "county",
    "year",
    "proposed_use",
    "well_type",
    "location_error",
    "map_eligible",
    "spatial_duplicate",
    "sdr_match_count",
    "match_status",
    "company_name",
    "driller_name",
    "license_number",
    "drilling_start_date",
    "drilling_end_date",
    "date_submitted",
]

write_csv(
    REPORT_LINKS,
    report_link_rows,
    report_fields
)

# ------------------------------------------------------------
# 6. WRITE COMPANY SPATIAL ACTIVITY
# ------------------------------------------------------------

company_rows = []

for key, count in company_counts.items():

    (
        cell_lat,
        cell_lon,
        county,
        year,
        proposed_use,
        company_name,
    ) = key

    company_rows.append({
        "latitude": cell_lat,
        "longitude": cell_lon,
        "county": county,
        "year": year,
        "proposed_use": proposed_use,
        "company_name": company_name,
        "distinct_reports": count,
    })

company_rows.sort(
    key=lambda r: r["distinct_reports"],
    reverse=True
)

write_csv(
    COMPANY_SPATIAL,
    company_rows,
    [
        "latitude",
        "longitude",
        "county",
        "year",
        "proposed_use",
        "company_name",
        "distinct_reports",
    ]
)

# ------------------------------------------------------------
# 7. WRITE DRILLER / COMPANY SPATIAL ACTIVITY
# ------------------------------------------------------------

driller_rows = []

for key, count in driller_company_counts.items():

    (
        cell_lat,
        cell_lon,
        county,
        year,
        proposed_use,
        company_name,
        driller_name,
        license_number,
    ) = key

    driller_rows.append({
        "latitude": cell_lat,
        "longitude": cell_lon,
        "county": county,
        "year": year,
        "proposed_use": proposed_use,
        "company_name": company_name,
        "driller_name": driller_name,
        "license_number": license_number,
        "distinct_reports": count,
    })

driller_rows.sort(
    key=lambda r: r["distinct_reports"],
    reverse=True
)

write_csv(
    DRILLER_SPATIAL,
    driller_rows,
    [
        "latitude",
        "longitude",
        "county",
        "year",
        "proposed_use",
        "company_name",
        "driller_name",
        "license_number",
        "distinct_reports",
    ]
)

# ------------------------------------------------------------
# 8. WRITE COUNTY / YEAR COMPANY ACTIVITY
# ------------------------------------------------------------

county_year_rows = []

for key, count in county_year_counts.items():

    county, year, company_name = key

    county_year_rows.append({
        "county": county,
        "year": year,
        "company_name": company_name,
        "distinct_reports": count,
    })

county_year_rows.sort(
    key=lambda r: r["distinct_reports"],
    reverse=True
)

write_csv(
    COMPANY_COUNTY_YEAR,
    county_year_rows,
    [
        "county",
        "year",
        "company_name",
        "distinct_reports",
    ]
)

# ------------------------------------------------------------
# 9. SUMMARY / RECONCILIATION
# ------------------------------------------------------------

summary = {
    "spatial_source": str(SPATIAL_SOURCE),
    "sdr_source": str(SDR_SOURCE),

    "spatial_source_rows": spatial_rows,
    "spatial_distinct_report_ids": len(spatial_seen_ids),
    "spatial_missing_report_ids": spatial_missing_ids,
    "spatial_duplicate_report_ids": spatial_duplicate_ids,

    "sdr_source_rows": sdr_rows,
    "sdr_unique_report_ids": len(sdr_by_report),
    "sdr_missing_report_ids": sdr_missing_ids,
    "sdr_duplicate_report_ids": len(duplicate_ids),
    "sdr_duplicate_rows": sum(
        len(records) for records in duplicate_ids.values()
    ),

    "matched_spatial_rows": matched_rows,
    "resolved_duplicate_identity_consistent_rows": resolved_duplicate_rows,
    "ambiguous_duplicate_sdr_rows": ambiguous_rows,
    "unmatched_spatial_rows": unmatched_rows,

    "matched_rows_with_company": matched_with_company,
    "matched_rows_without_company": matched_without_company,

    "invalid_coordinate_rows": invalid_coordinate_rows,
    "outside_texas_bounds": outside_texas_rows,
    "invalid_year_rows": invalid_year_rows,
    "map_eligible_spatial_rows": map_eligible_rows,

    "company_attribution_eligible_rows": attribution_eligible_rows,

    "company_spatial_aggregate_rows": len(company_rows),
    "driller_spatial_aggregate_rows": len(driller_rows),
    "company_county_year_aggregate_rows": len(county_year_rows),

    "grid_size_degrees": GRID_SIZE,
    "texas_bounds": TX_BOUNDS,

    "outputs": {
        "report_links": str(REPORT_LINKS),
        "company_spatial": str(COMPANY_SPATIAL),
        "driller_company_spatial": str(DRILLER_SPATIAL),
        "company_county_year": str(COMPANY_COUNTY_YEAR),
        "duplicate_audit": str(DUPLICATE_AUDIT),
    },
}

with SUMMARY.open("w", encoding="utf-8") as f:
    json.dump(summary, f, indent=2)

# ------------------------------------------------------------
# 10. PRINT RESULTS
# ------------------------------------------------------------

print("\n" + "=" * 70)
print("SPATIAL BUSINESS LINKING COMPLETE")
print("=" * 70)

for key, value in summary.items():
    if key != "outputs":
        print(f"{key}: {value}")

print("\nOUTPUT FILES")

for path in [
    REPORT_LINKS,
    COMPANY_SPATIAL,
    DRILLER_SPATIAL,
    COMPANY_COUNTY_YEAR,
    DUPLICATE_AUDIT,
    SUMMARY,
]:
    size_mb = path.stat().st_size / (1024 * 1024)
    print(f"{path} ({size_mb:.1f} MB)")
