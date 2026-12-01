
import csv
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

path = Path("SDRDownload/SDRDownload/WellData.txt")
groups = defaultdict(list)

with path.open("r", encoding="cp1252", newline="") as f:
    for row in csv.DictReader(f, delimiter="|"):
        report_id = (row.get("WellReportTrackingNumber") or "").strip()
        groups[report_id].append(row)

duplicate_groups = {
    report_id: rows
    for report_id, rows in groups.items()
    if len(rows) > 1
}

exact_groups = 0
conflicting_groups = 0

for report_id, rows in duplicate_groups.items():
    if all(row == rows[0] for row in rows[1:]):
        exact_groups += 1
    else:
        conflicting_groups += 1
        print(f"\nCONFLICT: {report_id}")
        for row in rows:
            print({
                k: v for k, v in row.items()
                if v and k in [
                    "LicenseNumber", "DrillerName", "CompanyName",
                    "DrillingStartDate", "DrillingEndDate",
                    "County", "CoordDDLat", "CoordDDLong"
                ]
            })

print(f"Duplicate ID groups: {len(duplicate_groups):,}")
print(f"Exact duplicate groups: {exact_groups:,}")
print(f"Conflicting duplicate groups: {conflicting_groups:,}")
print(f"Excess rows: {sum(len(v)-1 for v in duplicate_groups.values()):,}")
