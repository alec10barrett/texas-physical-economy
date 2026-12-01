
import csv
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

path = Path("SDRDownload/SDRDownload/WellData.txt")
duplicates = defaultdict(list)

with path.open("r", encoding="cp1252", newline="") as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        report_id = row["WellReportTrackingNumber"].strip()
        duplicates[report_id].append({
            "license": row["LicenseNumber"].strip(),
            "driller": row["DrillerName"].strip(),
            "company": row["CompanyName"].strip(),
            "start": row["DrillingStartDate"].strip(),
            "end": row["DrillingEndDate"].strip(),
            "county": row["County"].strip(),
            "latitude": row["CoordDDLat"].strip(),
            "longitude": row["CoordDDLong"].strip(),
        })

duplicate_groups = {
    report_id: rows
    for report_id, rows in duplicates.items()
    if len(rows) > 1
}

print(f"Duplicate ID groups: {len(duplicate_groups):,}")
print(f"Rows in duplicate groups: {sum(map(len, duplicate_groups.values())):,}")
print(f"Excess rows: {sum(len(v) - 1 for v in duplicate_groups.values()):,}")

for report_id, rows in duplicate_groups.items():
    print(f"\nReport ID: {report_id}")
    for row in rows:
        print(row)
