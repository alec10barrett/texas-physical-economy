
import csv
from pathlib import Path

csv.field_size_limit(10_000_000)

path = Path("SDRDownload/SDRDownload/WellData.txt")
target_ids = {"597871", "597870"}
groups = {report_id: [] for report_id in target_ids}

with path.open("r", encoding="cp1252", newline="") as f:
    reader = csv.DictReader(f, delimiter="|")
    for row in reader:
        report_id = (row.get("WellReportTrackingNumber") or "").strip()
        if report_id in target_ids:
            groups[report_id].append(row)

for report_id, rows in groups.items():
    print(f"\n{'=' * 60}")
    print(f"REPORT {report_id}: {len(rows)} rows")
    print("=" * 60)

    if len(rows) < 2:
        continue

    keys = rows[0].keys()
    differences = []

    for key in keys:
        values = [row.get(key, "") for row in rows]
        if len(set(values)) > 1:
            differences.append(key)
            print(f"\n{key}:")
            for i, value in enumerate(values, 1):
                print(f"  Row {i}: {repr(value)}")

    if not differences:
        print("No differences found.")
