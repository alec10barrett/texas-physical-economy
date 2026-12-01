import csv
import json
import re
from collections import defaultdict, Counter
from difflib import SequenceMatcher
from pathlib import Path

csv.field_size_limit(10_000_000)

PRIMARY = "Water Well Driller/Pump Installer"
SUFFIXES = {"JR", "SR", "II", "III", "IV"}

def clean_tokens(value):
    value = (value or "").upper()
    value = re.sub(r"[^A-Z0-9, ]", " ", value)
    return [x for x in re.sub(r"\s+", " ", value).split() if x]

def parse_name(value):
    """
    Parse either SURNAME, GIVEN MIDDLE or GIVEN MIDDLE SURNAME.
    Returns given name, surname, and remaining name tokens.
    """
    value = (value or "").strip().upper()

    if not value:
        return None

    if "," in value:
        surname_part, given_part = value.split(",", 1)
        surname_tokens = clean_tokens(surname_part)
        given_tokens = clean_tokens(given_part)
        if not surname_tokens or not given_tokens:
            return None
        surname = surname_tokens[-1]
        given = given_tokens[0]
        middle = given_tokens[1:]
    else:
        parts = clean_tokens(value)
        parts = [p for p in parts if p not in SUFFIXES]
        if len(parts) < 2:
            return None
        given = parts[0]
        surname = parts[-1]
        middle = parts[1:-1]

    middle = [x for x in middle if x not in SUFFIXES]
    return {
        "given": given,
        "surname": surname,
        "middle": middle,
    }

def ratio(a, b):
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()

def compare_names(a, b):
    pa = parse_name(a)
    pb = parse_name(b)

    if not pa or not pb:
        return "unparseable", 0.0

    given_score = ratio(pa["given"], pb["given"])
    surname_score = ratio(pa["surname"], pb["surname"])

    if given_score == 1.0 and surname_score == 1.0:
        return "exact_first_surname", 1.0

    if (
        (given_score == 1.0 and surname_score >= 0.90)
        or (surname_score == 1.0 and given_score >= 0.90)
    ):
        return "likely_spelling_variant", min(given_score, surname_score)

    if surname_score == 1.0 and given_score >= 0.70:
        return "surname_match_given_name_variant", given_score

    if given_score == 1.0 and surname_score >= 0.70:
        return "given_name_match_surname_variant", surname_score

    return "name_mismatch", min(given_score, surname_score)

tdlr_path = sorted(
    Path("data/raw").glob("tdlr_water_well_licenses_*.json")
)[-1]

with tdlr_path.open(encoding="utf-8") as f:
    records = json.load(f)["records"]

registry = {
    (r.get("license_number") or "").strip(): r
    for r in records
    if r.get("license_type") == PRIMARY
}

stats = defaultdict(lambda: {
    "reports": set(),
    "names": Counter(),
})

with open(
    "SDRDownload/SDRDownload/WellData.txt",
    encoding="cp1252",
    newline=""
) as f:
    reader = csv.DictReader(f, delimiter="|")

    for row in reader:
        number = (row.get("LicenseNumber") or "").strip()
        if number not in registry:
            continue

        report_id = (row.get("WellReportTrackingNumber") or "").strip()
        name = (row.get("DrillerName") or "").strip()

        if report_id:
            stats[number]["reports"].add(report_id)
        if name:
            stats[number]["names"][name] += 1

results = []

for number, item in stats.items():
    record = registry[number]

    tdlr_candidates = [
        (field, (record.get(field) or "").strip())
        for field in ("business_name", "owner_name")
        if (record.get(field) or "").strip()
    ]

    comparisons = []

    for field, tdlr_name in tdlr_candidates:
        for sdr_name, frequency in item["names"].items():
            category, score = compare_names(tdlr_name, sdr_name)
            comparisons.append({
                "field": field,
                "tdlr_name": tdlr_name,
                "sdr_name": sdr_name,
                "category": category,
                "score": score,
                "frequency": frequency,
            })

    priority = {
        "exact_first_surname": 5,
        "likely_spelling_variant": 4,
        "surname_match_given_name_variant": 3,
        "given_name_match_surname_variant": 2,
        "name_mismatch": 1,
        "unparseable": 0,
    }

    best = max(
        comparisons,
        key=lambda x: (
            priority[x["category"]],
            x["frequency"],
            x["score"],
        ),
        default=None,
    )

    if best:
        category = best["category"]
        tdlr_name = best["tdlr_name"]
        sdr_name = best["sdr_name"]
        matched_field = best["field"]
        score = best["score"]
    else:
        category = "missing_name"
        tdlr_name = ""
        sdr_name = ""
        matched_field = ""
        score = 0.0

    results.append({
        "license_number": number,
        "tdlr_name": tdlr_name,
        "tdlr_name_field": matched_field,
        "best_sdr_name": sdr_name,
        "name_category": category,
        "name_similarity": round(score, 3),
        "distinct_sdr_names": len(item["names"]),
        "distinct_sdr_reports": len(item["reports"]),
        "sdr_name_variants": " | ".join(
            name for name, _ in item["names"].most_common(10)
        ),
    })

results.sort(
    key=lambda r: (
        priority.get(r["name_category"], 0),
        -r["distinct_sdr_reports"],
    ),
    reverse=True,
)

out = Path("data/processed/water_well_crosswalk")
out.mkdir(parents=True, exist_ok=True)
output = out / "matched_driller_name_validation_v2.csv"

with output.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
    writer.writeheader()
    writer.writerows(results)

print("=" * 65)
print("MATCHED DRILLER NAME VALIDATION V2")
print("=" * 65)
print(f"Matched licenses evaluated: {len(results):,}")

print("\nLicense counts by category:")
for category, count in Counter(
    r["name_category"] for r in results
).most_common():
    print(f"  {category}: {count:,}")

print("\nReport counts by category:")
for category in sorted(set(r["name_category"] for r in results)):
    count = sum(
        r["distinct_sdr_reports"]
        for r in results
        if r["name_category"] == category
    )
    print(f"  {category}: {count:,}")

print("\nLargest remaining mismatches:")
mismatches = [
    r for r in results
    if r["name_category"] == "name_mismatch"
]
for r in sorted(
    mismatches,
    key=lambda x: x["distinct_sdr_reports"],
    reverse=True,
)[:20]:
    print(
        f"\nLicense {r['license_number']}: "
        f"{r['distinct_sdr_reports']:,} reports"
        f"\n  TDLR: {r['tdlr_name']}"
        f"\n  SDR:  {r['best_sdr_name']}"
        f"\n  Variants: {r['sdr_name_variants']}"
    )

print(f"\nSaved: {output}")
