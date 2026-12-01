import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

PRIMARY = "Water Well Driller/Pump Installer"

tdlr_path = sorted(
    Path("data/raw").glob("tdlr_water_well_licenses_*.json")
)[-1]

with tdlr_path.open(encoding="utf-8") as f:
    records = json.load(f)["records"]

registry = {
    (r.get("license_number") or "").strip()
    for r in records
    if r.get("license_type") == PRIMARY
}

stats = defaultdict(lambda: {
    "reports": set(),
    "names": Counter(),
    "companies": Counter(),
    "counties": Counter(),
    "dates": [],
})

with open(
    "SDRDownload/SDRDownload/WellData.txt",
    encoding="cp1252",
    newline=""
) as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        number = (row.get("LicenseNumber") or "").strip()

        if not number or number in {
            "UNKNOWN", "N/A", "NA", "NONE", "NULL", "0"
        }:
            continue

        if number in registry:
            continue

        item = stats[number]
        item["reports"].add(row["WellReportTrackingNumber"])

        name = (row.get("DrillerName") or "").strip()
        company = (row.get("CompanyName") or "").strip()
        county = (row.get("County") or "").strip()
        date = (row.get("DrillingStartDate") or "").strip()

        if name:
            item["names"][name] += 1
        if company:
            item["companies"][company] += 1
        if county:
            item["counties"][county] += 1
        if date:
            item["dates"].append(date)

# Summarize identifier-level history.
rows = []

for number, item in stats.items():
    dates = sorted(item["dates"])

    rows.append({
        "license_number": number,
        "distinct_reports": len(item["reports"]),
        "distinct_driller_names": len(item["names"]),
        "distinct_companies": len(item["companies"]),
        "first_drilling_date": dates[0] if dates else "",
        "last_drilling_date": dates[-1] if dates else "",
        "most_common_driller": item["names"].most_common(1)[0][0]
            if item["names"] else "",
        "most_common_company": item["companies"].most_common(1)[0][0]
            if item["companies"] else "",
        "top_counties": " | ".join(
            f"{k} ({v})" for k, v in item["counties"].most_common(5)
        ),
    })

rows.sort(key=lambda x: x["distinct_reports"], reverse=True)

out = Path("data/processed/water_well_crosswalk")
out.mkdir(parents=True, exist_ok=True)

output = out / "unmatched_license_history.csv"

with output.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)

# Report counts by last observed year.
last_years = Counter()
for row in rows:
    year = row["last_drilling_date"][:4]
    if year.isdigit():
        last_years[year] += row["distinct_reports"]

print("=" * 65)
print("UNMATCHED IDENTIFIER HISTORY")
print("=" * 65)
print(f"Unmatched identifiers: {len(rows):,}")
print(f"Distinct reports: {sum(r['distinct_reports'] for r in rows):,}")

print("\nReports grouped by identifier's last observed year:")
for year, count in sorted(last_years.items()):
    print(f"  {year}: {count:,}")

print("\nTop 25 unmatched identifiers:")
for row in rows[:25]:
    print(
        f"\n{row['license_number']}: "
        f"{row['distinct_reports']:,} reports"
        f"\n  Driller: {row['most_common_driller']}"
        f"\n  Company: {row['most_common_company']}"
        f"\n  Names/companies: "
        f"{row['distinct_driller_names']}/"
        f"{row['distinct_companies']}"
        f"\n  Activity: {row['first_drilling_date']} "
        f"to {row['last_drilling_date']}"
    )

print(f"\nSaved: {output}")
