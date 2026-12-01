import csv
import json
import re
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
    (r.get("license_number") or "").strip().upper()
    for r in records
    if r.get("license_type") == PRIMARY
}

stats = defaultdict(lambda: {
    "reports": set(),
    "names": Counter(),
    "companies": Counter(),
    "counties": Counter(),
    "examples": [],
})

with open(
    "SDRDownload/SDRDownload/WellData.txt",
    encoding="cp1252",
    newline=""
) as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        number = (row.get("LicenseNumber") or "").strip().upper()
        if not number or number in {"UNKNOWN", "N/A", "NA", "NONE", "NULL", "0"}:
            continue
        if number in registry:
            continue

        item = stats[number]
        item["reports"].add(row.get("WellReportTrackingNumber"))
        item["names"][row.get("DrillerName", "").strip()] += 1
        item["companies"][row.get("CompanyName", "").strip()] += 1
        item["counties"][row.get("County", "").strip()] += 1

        if len(item["examples"]) < 2:
            item["examples"].append({
                "report_id": row.get("WellReportTrackingNumber"),
                "driller": row.get("DrillerName"),
                "company": row.get("CompanyName"),
                "county": row.get("County"),
                "start_date": row.get("DrillingStartDate"),
                "end_date": row.get("DrillingEndDate"),
            })

print("=" * 70)
print("UNMATCHED PRIMARY DRILLER IDENTIFIERS")
print("=" * 70)
print(f"Unique unmatched identifiers: {len(stats):,}")
print(f"Distinct unmatched reports: {sum(len(x['reports']) for x in stats.values()):,}")

formats = Counter()
for number in stats:
    if number.isdigit():
        formats["numeric"] += 1
    elif re.fullmatch(r"[A-Z0-9]+", number):
        formats["alphanumeric"] += 1
    elif re.fullmatch(r"[A-Z0-9 -]+", number):
        formats["contains spaces or hyphens"] += 1
    else:
        formats["other punctuation/format"] += 1

print("\nIdentifier format categories:")
for label, count in formats.most_common():
    print(f"  {label}: {count:,}")

print("\nIdentifier length distribution:")
for length, count in sorted(Counter(map(len, stats)).items()):
    print(f"  {length} characters: {count:,}")

print("\nTop 30 unmatched identifiers by distinct report count:")
for number, item in sorted(
    stats.items(),
    key=lambda x: len(x[1]["reports"]),
    reverse=True
)[:30]:
    print(
        f"\n{number!r}: {len(item['reports']):,} reports"
        f"\n  Drillers: {item['names'].most_common(3)}"
        f"\n  Companies: {item['companies'].most_common(3)}"
        f"\n  Counties: {item['counties'].most_common(5)}"
        f"\n  Examples: {item['examples']}"
    )

print("\nPotential leading-zero identifiers:")
for number in sorted(stats):
    if number.isdigit() and len(number) > 1 and number.startswith("0"):
        print(f"  {number}: {len(stats[number]['reports']):,} reports")
