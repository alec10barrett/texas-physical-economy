
import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def clean(value):
    if value is None or str(value).strip() == "":
        return "Unknown"
    return str(value).strip()


def parse_date(value):
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(
            float(value) / 1000,
            tz=timezone.utc
        )
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def write_counter_csv(path, counter, first_col, first_label):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=[first_col, "record_count"]
        )
        writer.writeheader()
        for key, count in counter.most_common():
            writer.writerow({
                first_col: key,
                "record_count": count
            })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_file", help="Input TWDB JSONL snapshot")
    args = parser.parse_args()

    source = Path(args.input_file)
    if not source.exists():
        raise FileNotFoundError(source)

    output_dir = Path("data/processed/twdb_well_reports")
    output_dir.mkdir(parents=True, exist_ok=True)

    counts = Counter()
    missing = Counter()
    years = Counter()
    counties = Counter()
    uses = Counter()
    well_types = Counter()
    county_year_use = Counter()
    location_errors = Counter()

    tracking_ids = Counter()
    well_info_ids = Counter()

    min_date = None
    max_date = None
    invalid_dates = 0
    missing_coordinates = 0
    invalid_coordinates = 0
    outside_texas_bbox = 0
    geometry_mismatches = 0

    # Approximate Texas bounding box, used only as a screening check.
    texas_bbox = {
        "min_lon": -106.7,
        "max_lon": -93.5,
        "min_lat": 25.8,
        "max_lat": 36.6,
    }

    with source.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            record = json.loads(line)
            attrs = record.get("attributes") or {}
            geometry = record.get("geometry") or {}

            counts["records"] += 1

            # Important fields and missingness
            important_fields = [
                "WellReportTrackingNumber",
                "WellType",
                "ProposedUse",
                "County",
                "LatitudeDD",
                "LongitudeDD",
                "DateOfWellCompletion",
                "BoreholeDepthFt",
                "LocationError",
                "WellInfoId",
            ]

            for field in important_fields:
                value = attrs.get(field)
                if value is None or str(value).strip() == "":
                    missing[field] += 1

            # Report and well identifiers
            tracking = attrs.get("WellReportTrackingNumber")
            if tracking is not None:
                tracking_ids[str(tracking).strip()] += 1

            well_info = attrs.get("WellInfoId")
            if well_info is not None:
                well_info_ids[str(well_info).strip()] += 1

            # Categories
            county = clean(attrs.get("County"))
            use = clean(attrs.get("ProposedUse"))
            well_type = clean(attrs.get("WellType"))

            counties[county] += 1
            uses[use] += 1
            well_types[well_type] += 1

            # Completion dates
            dt = parse_date(attrs.get("DateOfWellCompletion"))
            if dt is None:
                invalid_dates += 1
                year = "Unknown"
            else:
                year = str(dt.year)
                min_date = dt if min_date is None else min(min_date, dt)
                max_date = dt if max_date is None else max(max_date, dt)

            years[year] += 1
            county_year_use[(county, year, use)] += 1

            # Coordinates
            lat = attrs.get("LatitudeDD")
            lon = attrs.get("LongitudeDD")

            try:
                lat = float(lat)
                lon = float(lon)
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError("Invalid coordinate range")
            except (ValueError, TypeError):
                missing_coordinates += 1
                lat = lon = None

            if lat is not None and lon is not None:
                if not (
                    texas_bbox["min_lat"] <= lat <= texas_bbox["max_lat"]
                    and texas_bbox["min_lon"] <= lon <= texas_bbox["max_lon"]
                ):
                    outside_texas_bbox += 1

                # Compare attribute coordinates to returned geometry.
                try:
                    gx = float(geometry["x"])
                    gy = float(geometry["y"])
                    if abs(lon - gx) > 0.0001 or abs(lat - gy) > 0.0001:
                        geometry_mismatches += 1
                except (KeyError, ValueError, TypeError):
                    pass

            # Location error values
            location_errors[clean(attrs.get("LocationError"))] += 1

    duplicate_tracking_groups = sum(
        1 for n in tracking_ids.values() if n > 1
    )
    duplicate_tracking_excess = sum(
        n - 1 for n in tracking_ids.values() if n > 1
    )

    repeated_well_info_groups = sum(
        1 for n in well_info_ids.values() if n > 1
    )
    repeated_well_info_excess = sum(
        n - 1 for n in well_info_ids.values() if n > 1
    )

    summary = {
        "source_file": str(source),
        "profiled_at": datetime.now(timezone.utc).isoformat(),
        "total_records": counts["records"],
        "unique_tracking_numbers": len(tracking_ids),
        "duplicate_tracking_number_groups": duplicate_tracking_groups,
        "duplicate_tracking_number_excess_records": duplicate_tracking_excess,
        "unique_well_info_ids": len(well_info_ids),
        "repeated_well_info_id_groups": repeated_well_info_groups,
        "repeated_well_info_id_excess_records": repeated_well_info_excess,
        "valid_completion_dates": counts["records"] - invalid_dates,
        "invalid_or_missing_dates": invalid_dates,
        "earliest_completion_date": min_date.isoformat() if min_date else None,
        "latest_completion_date": max_date.isoformat() if max_date else None,
        "missing_or_invalid_coordinate_pairs": missing_coordinates,
        "coordinates_outside_approximate_texas_bbox": outside_texas_bbox,
        "attribute_geometry_mismatches": geometry_mismatches,
        "missing_fields": dict(missing),
    }

    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8"
    )

    write_counter_csv(output_dir / "by_year.csv", years, "year", "year")
    write_counter_csv(output_dir / "by_county.csv", counties, "county", "county")
    write_counter_csv(output_dir / "by_proposed_use.csv", uses, "proposed_use", "use")
    write_counter_csv(output_dir / "by_well_type.csv", well_types, "well_type", "type")
    write_counter_csv(output_dir / "by_location_error.csv", location_errors, "location_error", "error")

    with (output_dir / "by_county_year_use.csv").open(
        "w", newline="", encoding="utf-8"
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["county", "year", "proposed_use", "record_count"]
        )
        writer.writeheader()
        for (county, year, use), count in sorted(county_year_use.items()):
            writer.writerow({
                "county": county,
                "year": year,
                "proposed_use": use,
                "record_count": count,
            })

    print("\n=== TWDB WELL REPORT PROFILE ===")
    print(json.dumps(summary, indent=2))
    print(f"\nReports saved to: {output_dir.resolve()}")


if __name__ == "__main__":
    main()
