import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

SOURCE = Path("SDRDownload/SDRDownload/WellData.txt")
OUT = Path("data/processed/industry_intelligence")
OUT.mkdir(parents=True, exist_ok=True)

INVALID = {"", "UNKNOWN", "N/A", "NA", "NONE", "NULL", "0", "10000"}

def clean(value):
    return (value or "").strip()

def normalize_company(value):
    value = (value or "").upper()
    value = re.sub(r"[^A-Z0-9 ]", " ", value)
    return re.sub(r"\s+", " ", value).strip()

# One record per license/company relationship.
affiliations = defaultdict(lambda: {
    "reports": set(),
    "names": Counter(),
    "raw_companies": Counter(),
    "dates": [],
    "years": set(),
    "counties": set(),
})

license_names = defaultdict(Counter)
license_reports = defaultdict(set)

with SOURCE.open(encoding="cp1252", newline="") as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        license_number = clean(row.get("LicenseNumber"))
        if license_number.upper() in INVALID:
            continue

        report_id = clean(row.get("WellReportTrackingNumber"))
        if not report_id:
            continue

        company_raw = clean(row.get("CompanyName"))
        company_key = normalize_company(company_raw) or "[NO COMPANY]"
        driller_name = clean(row.get("DrillerName"))
        date = clean(row.get("DrillingStartDate"))
        year = date[:4] if date[:4].isdigit() else ""
        county = clean(row.get("County")).upper()

        key = (license_number, company_key)
        item = affiliations[key]

        item["reports"].add(report_id)

        if driller_name:
            item["names"][driller_name] += 1
            license_names[license_number][driller_name] += 1

        if company_raw:
            item["raw_companies"][company_raw] += 1

        if date:
            item["dates"].append(date)

        if year:
            item["years"].add(year)

        if county:
            item["counties"].add(county)

        license_reports[license_number].add(report_id)

# Create one row per driller/company affiliation.
rows = []

for (license_number, company_key), item in affiliations.items():
    dates = sorted(item["dates"])
    years = sorted(item["years"])
    names = item["names"].most_common()

    rows.append({
        "license_number": license_number,
        "driller_name": names[0][0] if names else "",
        "company_key": company_key,
        "reported_company_names": " | ".join(
            name for name, _ in item["raw_companies"].most_common(8)
        ),
        "distinct_reports": len(item["reports"]),
        "first_drilling_date": dates[0] if dates else "",
        "last_drilling_date": dates[-1] if dates else "",
        "first_year": years[0] if years else "",
        "last_year": years[-1] if years else "",
        "county_count": len(item["counties"]),
        "counties": " | ".join(sorted(item["counties"])),
        "reported_driller_names": " | ".join(
            name for name, _ in names[:8]
        ),
    })

rows.sort(
    key=lambda r: (
        r["license_number"],
        r["first_drilling_date"],
    )
)

def write_csv(path, data):
    if not data:
        print(f"No rows to write: {path}")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0].keys()))
        writer.writeheader()
        writer.writerows(data)

write_csv(OUT / "driller_company_history.csv", rows)

# Summarize each driller's company footprint.
by_license = defaultdict(list)
for row in rows:
    by_license[row["license_number"]].append(row)

multi_rows = []

for license_number, items in by_license.items():
    if len(items) < 2:
        continue

    items.sort(key=lambda r: r["first_drilling_date"])
    total_reports = len(license_reports[license_number])
    names = license_names[license_number].most_common()

    multi_rows.append({
        "license_number": license_number,
        "driller_name": names[0][0] if names else "",
        "distinct_company_groups": len(items),
        "distinct_reports": total_reports,
        "company_history": " || ".join(
            f"{r['company_key']} "
            f"[{r['first_year']}-{r['last_year']}; "
            f"{r['distinct_reports']} reports]"
            for r in items
        ),
        "company_names": " | ".join(
            r["company_key"] for r in items
        ),
    })

multi_rows.sort(
    key=lambda r: (
        r["distinct_company_groups"],
        r["distinct_reports"],
    ),
    reverse=True,
)

write_csv(OUT / "multi_company_drillers.csv", multi_rows)

# Summary metrics
company_count_distribution = Counter(
    len(items) for items in by_license.values()
)

licenses = len(by_license)
multi_company = sum(
    1 for items in by_license.values() if len(items) > 1
)

# Count potential sequential changes vs overlapping date ranges.
sequential = 0
overlapping = 0

for items in by_license.values():
    if len(items) < 2:
        continue

    items = sorted(
        items,
        key=lambda r: r["first_drilling_date"]
    )

    has_overlap = False

    for previous, current in zip(items, items[1:]):
        if (
            previous["last_drilling_date"]
            and current["first_drilling_date"]
            and current["first_drilling_date"]
                <= previous["last_drilling_date"]
        ):
            has_overlap = True

    if has_overlap:
        overlapping += 1
    else:
        sequential += 1

print("=" * 68)
print("DRILLER-COMPANY AFFILIATION ANALYSIS")
print("=" * 68)
print(f"Driller license identifiers analyzed: {licenses:,}")
print(f"Drillers with multiple company groups: {multi_company:,}")
print(
    f"Share with multiple company groups: "
    f"{multi_company / licenses * 100:.1f}%"
    if licenses else ""
)

print("\nCompany-group count per driller:")
for count, number in sorted(company_count_distribution.items()):
    print(f"  {count} company group(s): {number:,} drillers")

print("\nMultiple-company histories:")
print(f"  No observed date overlap: {sequential:,}")
print(f"  Date overlap detected: {overlapping:,}")

print("\nTOP 25 MULTI-COMPANY DRILLERS")
for row in multi_rows[:25]:
    print(
        f"\n{row['driller_name']} | License {row['license_number']}"
        f"\n  Reports: {row['distinct_reports']:,}"
        f"\n  Company groups: {row['distinct_company_groups']}"
        f"\n  History: {row['company_history']}"
    )

print(f"\nSaved outputs under: {OUT}")
