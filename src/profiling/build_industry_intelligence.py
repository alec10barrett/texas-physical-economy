import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

SOURCE = Path("SDRDownload/SDRDownload/WellData.txt")
OUT = Path("data/processed/industry_intelligence")
OUT.mkdir(parents=True, exist_ok=True)

def normalize_company(value):
    """Conservative normalization: case, punctuation, and whitespace only."""
    value = (value or "").upper()
    value = re.sub(r"[^A-Z0-9 ]", " ", value)
    return re.sub(r"\s+", " ", value).strip()

def clean(value):
    return (value or "").strip()

companies = defaultdict(lambda: {
    "reports": set(),
    "counties": set(),
    "years": set(),
    "drillers": set(),
    "licenses": set(),
    "uses": Counter(),
    "names": Counter(),
    "year_reports": defaultdict(set),
})

relationships = defaultdict(lambda: {
    "reports": set(),
    "driller_names": Counter(),
    "years": set(),
    "counties": set(),
})

county_year_use = defaultdict(set)
all_company_reports = set()
all_report_ids = set()
missing_company_reports = set()
special_license_reports = set()

with SOURCE.open(encoding="cp1252", newline="") as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        report_id = clean(row.get("WellReportTrackingNumber"))
        if not report_id:
            continue

        all_report_ids.add(report_id)

        company_raw = clean(row.get("CompanyName"))
        company_key = normalize_company(company_raw)

        license = clean(row.get("LicenseNumber"))
        driller = clean(row.get("DrillerName"))
        county = clean(row.get("County")).upper()
        proposed_use = clean(row.get("ProposedUse"))
        date = clean(row.get("DrillingStartDate"))
        year = date[:4] if date[:4].isdigit() else ""

        if license == "10000":
            special_license_reports.add(report_id)

        if not company_key:
            missing_company_reports.add(report_id)
        else:
            item = companies[company_key]
            item["reports"].add(report_id)

            if county:
                item["counties"].add(county)
            if year:
                item["years"].add(year)
                item["year_reports"][year].add(report_id)
            if driller:
                item["drillers"].add(driller)
            if license and license not in {"UNKNOWN", "N/A", "NA", "NONE", "NULL", "0"}:
                item["licenses"].add(license)
            if proposed_use:
                item["uses"][proposed_use] += 1
            item["names"][company_raw] += 1

            all_company_reports.add(report_id)

            if year and county and proposed_use:
                county_year_use[(county, year, proposed_use)].add(report_id)

            # Use license number as the provisional driller key.
            # If absent, fall back to the reported name.
            driller_key = license or (
                "NAME:" + normalize_company(driller)
                if driller else "UNKNOWN"
            )

            rel = relationships[(company_key, driller_key)]
            rel["reports"].add(report_id)
            rel["years"].add(year) if year else None
            rel["counties"].add(county) if county else None
            if driller:
                rel["driller_names"][driller] += 1

# Company profile output
company_rows = []

for key, item in companies.items():
    years = sorted(item["years"])
    top_use = item["uses"].most_common(1)
    top_county = Counter()

    # Derive a simple county footprint from relationship records below.
    for (company_key, _), rel in relationships.items():
        if company_key == key:
            top_county.update({
                county: 1 for county in rel["counties"]
            })

    company_rows.append({
        "company_key": key,
        "reported_company_names": " | ".join(
            name for name, _ in item["names"].most_common(8)
        ),
        "distinct_reports": len(item["reports"]),
        "distinct_driller_licenses": len(item["licenses"]),
        "distinct_driller_names": len(item["drillers"]),
        "county_count": len(item["counties"]),
        "counties": " | ".join(sorted(item["counties"])),
        "first_year": years[0] if years else "",
        "last_year": years[-1] if years else "",
        "most_common_proposed_use": top_use[0][0] if top_use else "",
    })

company_rows.sort(
    key=lambda x: x["distinct_reports"],
    reverse=True,
)

def write_csv(path, rows):
    if not rows:
        print(f"No rows to write: {path}")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

write_csv(OUT / "company_profiles.csv", company_rows)

# Driller-company relationship output
relationship_rows = []

for (company_key, driller_key), item in relationships.items():
    years = sorted(y for y in item["years"] if y)
    names = item["driller_names"].most_common()

    relationship_rows.append({
        "company_key": company_key,
        "driller_key": driller_key,
        "driller_license_number": (
            driller_key if not driller_key.startswith("NAME:")
            and driller_key != "UNKNOWN" else ""
        ),
        "driller_name": names[0][0] if names else "",
        "distinct_reports": len(item["reports"]),
        "county_count": len(item["counties"]),
        "counties": " | ".join(sorted(item["counties"])),
        "first_year": years[0] if years else "",
        "last_year": years[-1] if years else "",
        "reported_name_variants": " | ".join(
            name for name, _ in names[:8]
        ),
    })

relationship_rows.sort(
    key=lambda x: x["distinct_reports"],
    reverse=True,
)

write_csv(
    OUT / "driller_company_relationships.csv",
    relationship_rows,
)

# Company-year output
company_year_rows = []

for key, item in companies.items():
    for year, report_ids in item["year_reports"].items():
        company_year_rows.append({
            "company_key": key,
            "year": year,
            "distinct_reports": len(report_ids),
        })

company_year_rows.sort(
    key=lambda x: (x["company_key"], x["year"])
)

write_csv(
    OUT / "company_year_activity.csv",
    company_year_rows,
)

# County-year-use output
county_rows = [
    {
        "county": county,
        "year": year,
        "proposed_use": use,
        "distinct_reports": len(report_ids),
    }
    for (county, year, use), report_ids in county_year_use.items()
]

county_rows.sort(
    key=lambda x: (x["county"], x["year"], x["proposed_use"])
)

write_csv(
    OUT / "county_year_proposed_use.csv",
    county_rows,
)

# Summary
ranked = company_rows
denominator = len(all_company_reports)

print("=" * 68)
print("TEXAS WATER-WELL INDUSTRY INTELLIGENCE")
print("=" * 68)
print(f"Distinct SDR report IDs: {len(all_report_ids):,}")
print(f"Reports with company names: {denominator:,}")
print(
    f"Reports without company names: "
    f"{len(missing_company_reports):,}"
)
print(
    f"Reports with special license value 10000: "
    f"{len(special_license_reports):,}"
)
print(f"Conservative normalized company groups: {len(companies):,}")
print(f"Driller-company relationships: {len(relationships):,}")

print("\nTOP 20 REPORTED COMPANIES")
for row in ranked[:20]:
    share = (
        row["distinct_reports"] / denominator * 100
        if denominator else 0
    )
    print(
        f"\n{row['company_key']}"
        f"\n  Reports: {row['distinct_reports']:,} ({share:.2f}%)"
        f"\n  Driller licenses/names: "
        f"{row['distinct_driller_licenses']}/"
        f"{row['distinct_driller_names']}"
        f"\n  Counties: {row['county_count']}"
        f"\n  Years: {row['first_year']}–{row['last_year']}"
        f"\n  Common use: {row['most_common_proposed_use']}"
    )

for n in (5, 10, 20):
    share = (
        sum(r["distinct_reports"] for r in ranked[:n])
        / denominator * 100
        if denominator else 0
    )
    print(f"\nTop {n} company groups' share: {share:.1f}%")

print("\nTOP 20 DRILLER-COMPANY RELATIONSHIPS")
for row in relationship_rows[:20]:
    print(
        f"\n{row['driller_name'] or row['driller_key']} "
        f"| {row['company_key']}"
        f"\n  Reports: {row['distinct_reports']:,}"
        f"\n  Counties: {row['county_count']}"
        f"\n  Years: {row['first_year']}–{row['last_year']}"
    )

print(f"\nSaved outputs under: {OUT}")
