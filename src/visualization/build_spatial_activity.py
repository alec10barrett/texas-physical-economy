import csv
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twdb_raw import latest_complete_wells_jsonl  # noqa: E402

SOURCE = latest_complete_wells_jsonl()
OUTPUT = Path("data/processed/map/spatial_activity_grid.csv")
SUMMARY = Path("data/processed/map/spatial_activity_summary.json")

# Approximately a few miles across in Texas.
GRID_SIZE = 0.05

# Broad Texas bounding box. Records outside it are counted and excluded.
TX_BOUNDS = {
    "min_lat": 25.0,
    "max_lat": 37.0,
    "min_lon": -107.0,
    "max_lon": -93.0,
}

counts = defaultdict(lambda: [0, 0])
seen_report_ids = set()

stats = defaultdict(int)

def get_year(value):
    if value in (None, ""):
        return None
    try:
        timestamp = float(value) / 1000
        return datetime.fromtimestamp(
            timestamp, tz=timezone.utc
        ).year
    except (ValueError, TypeError, OverflowError, OSError):
        return None
import math

def grid_center(value):
    return round(
        (math.floor(value / GRID_SIZE) + 0.5) * GRID_SIZE,
        4
    )

print("Reading:", SOURCE)

with SOURCE.open(encoding="utf-8") as f:
    for line_number, line in enumerate(f, start=1):
        stats["source_rows"] += 1

        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            stats["malformed_json"] += 1
            continue

        attrs = record.get("attributes") or {}
        geometry = record.get("geometry") or {}

        report_id = attrs.get("WellReportTrackingNumber")

        if not report_id:
            stats["missing_report_id"] += 1
            continue

        report_id = str(report_id).strip()

        if report_id in seen_report_ids:
            stats["duplicate_report_rows"] += 1
            continue

        seen_report_ids.add(report_id)
        stats["distinct_report_ids"] += 1

        try:
            lon = float(geometry.get("x"))
            lat = float(geometry.get("y"))
        except (TypeError, ValueError):
            stats["missing_coordinates"] += 1
            continue

        if not (
            TX_BOUNDS["min_lat"] <= lat <= TX_BOUNDS["max_lat"]
            and TX_BOUNDS["min_lon"] <= lon <= TX_BOUNDS["max_lon"]
        ):
            stats["outside_texas_bounds"] += 1
            continue

        year = get_year(attrs.get("DateOfWellCompletion"))

        if year is None:
            stats["missing_or_invalid_year"] += 1
            continue

        county = (attrs.get("County") or "UNKNOWN").strip().upper()
        proposed_use = (attrs.get("ProposedUse") or "Unknown").strip()

        cell_lat = grid_center(lat)
        cell_lon = grid_center(lon)

        key = (cell_lat, cell_lon, county, year, proposed_use)

        counts[key][0] += 1

        # Preserve the source's LocationError value without interpreting it.
        if str(attrs.get("LocationError", "")).strip() == "1":
            counts[key][1] += 1

        if stats["source_rows"] % 100000 == 0:
            print(f"Processed {stats['source_rows']:,} source rows...")

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

fieldnames = [
    "latitude",
    "longitude",
    "county",
    "year",
    "proposed_use",
    "report_count",
    "location_error_1_reports",
]

with OUTPUT.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()

    for (lat, lon, county, year, proposed_use), values in sorted(counts.items()):
        writer.writerow({
            "latitude": lat,
            "longitude": lon,
            "county": county,
            "year": year,
            "proposed_use": proposed_use,
            "report_count": values[0],
            "location_error_1_reports": values[1],
        })

summary = dict(stats)
summary["grid_rows"] = len(counts)
summary["grid_size_degrees"] = GRID_SIZE
summary["source_file"] = str(SOURCE)
summary["output_file"] = str(OUTPUT)

with SUMMARY.open("w", encoding="utf-8") as f:
    json.dump(summary, f, indent=2)

print("\n" + "=" * 65)
print("SPATIAL AGGREGATION COMPLETE")
print("=" * 65)

for key, value in summary.items():
    print(f"{key}: {value}")

print("\nOutput:", OUTPUT)
print("Summary:", SUMMARY)
