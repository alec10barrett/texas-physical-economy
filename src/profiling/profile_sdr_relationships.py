
import csv
from pathlib import Path
from collections import Counter

csv.field_size_limit(10_000_000)
BASE = Path("SDRDownload/SDRDownload")
WELL_FILE = BASE / "WellData.txt"
PLUG_FILE = BASE / "PlugData.txt"


def profile_file(path, fields):
    print(f"\n{'=' * 65}")
    print(path.name)
    print("=" * 65)

    counts = Counter()
    distinct = {field: set() for field in fields}
    examples = {field: Counter() for field in fields}
    rows = 0

    with path.open("r", encoding="cp1252", newline="") as f:
        reader = csv.DictReader(f, delimiter="|")

        print("Columns:", len(reader.fieldnames or []))
        print("Headers:", reader.fieldnames)

        for row in reader:
            rows += 1

            for field in fields:
                value = (row.get(field) or "").strip()

                if value:
                    counts[field] += 1
                    distinct[field].add(value)
                    examples[field][value] += 1

    print(f"\nTotal rows: {rows:,}")

    for field in fields:
        present = counts[field]
        print(f"\n{field}")
        print(f"  Populated: {present:,} ({present / rows:.1%})")
        print(f"  Unique values: {len(distinct[field]):,}")
        print("  Most common:", examples[field].most_common(8))

    return rows


well_fields = [
    "WellReportTrackingNumber",
    "DrillerName",
    "CompanyName",
    "LicenseNumber",
    "ApprenticeRegistrationNumber",
    "DrillerCity",
    "DrillerState",
    "DrillerZip",
    "ProposedUse",
    "DrillingStartDate",
    "DrillingEndDate",
]

plug_fields = [
    "PluggingReportTrackingNumber",
    "WellReportTrackingNumber",
    "OriginalDrillerName",
    "OriginalLicenseNumber",
    "PluggerName",
    "LicenseNumber",
    "ApprenticeRegistrationNumber",
]

profile_file(WELL_FILE, well_fields)
profile_file(PLUG_FILE, plug_fields)


# Check the relationship between plugging reports and well reports.
print("\n" + "=" * 65)
print("WELL / PLUG REPORT RELATIONSHIP")
print("=" * 65)

well_ids = set()

with WELL_FILE.open("r", encoding="cp1252", newline="") as f:
    for row in csv.DictReader(f, delimiter="|"):
        value = (row.get("WellReportTrackingNumber") or "").strip()
        if value:
            well_ids.add(value)

plug_rows = 0
linked = 0
unlinked = 0

with PLUG_FILE.open("r", encoding="cp1252", newline="") as f:
    for row in csv.DictReader(f, delimiter="|"):
        plug_rows += 1
        value = (row.get("WellReportTrackingNumber") or "").strip()

        if value and value in well_ids:
            linked += 1
        else:
            unlinked += 1

print(f"Well report IDs: {len(well_ids):,}")
print(f"Plugging report rows: {plug_rows:,}")
print(f"Plugging rows linked to WellData: {linked:,}")
print(f"Plugging rows not linked: {unlinked:,}")
print(f"Link rate: {linked / plug_rows:.1%}" if plug_rows else "No plugging rows")
