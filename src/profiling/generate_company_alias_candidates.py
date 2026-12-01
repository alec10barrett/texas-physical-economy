import csv
import re
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path

csv.field_size_limit(10_000_000)

BASE = Path("data/processed/industry_intelligence")
OUT = BASE / "company_alias_candidates.csv"

# Generic industry/legal words add little identity evidence.
STOPWORDS = {
    "AND", "THE", "OF",
    "WATER", "WELL", "WELLS",
    "DRILL", "DRILLING", "DRILLER",
    "SERVICE", "SERVICES", "SVC", "SVCS",
    "COMPANY", "CO", "INC", "LLC", "LTD", "LP", "LLP",
    "CORP", "CORPORATION", "PLLC",
    "ENVIRONMENTAL",
}

def read_csv(filename):
    with (BASE / filename).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def tokens(name):
    return {
        t for t in re.findall(r"[A-Z0-9]+", name.upper())
        if len(t) >= 3 and t not in STOPWORDS
    }

def similarity(a, b):
    seq = SequenceMatcher(None, a, b).ratio()
    ta, tb = tokens(a), tokens(b)
    jaccard = len(ta & tb) / len(ta | tb) if ta | tb else 0
    return seq, jaccard

profiles = read_csv("company_profiles.csv")
relationships = read_csv("driller_company_relationships.csv")
year_activity = read_csv("company_year_activity.csv")

profile_by_key = {r["company_key"]: r for r in profiles}

# Build company -> driller-license and company -> year evidence.
company_drillers = defaultdict(set)
driller_companies = defaultdict(set)

for r in relationships:
    company = r["company_key"]
    license_number = r["driller_license_number"].strip()
    if license_number:
        company_drillers[company].add(license_number)
        driller_companies[license_number].add(company)

company_years = defaultdict(set)
for r in year_activity:
    company_years[r["company_key"]].add(r["year"])

# Candidate generation:
# 1. Companies sharing at least one distinctive name token.
# 2. Companies reported with the same driller license.
candidate_pairs = set()

token_index = defaultdict(set)
for company in profile_by_key:
    for token in tokens(company):
        token_index[token].add(company)

for token, companies in token_index.items():
    # Avoid combinatorial explosions from unusually common tokens.
    if len(companies) > 250:
        continue
    for a, b in combinations(sorted(companies), 2):
        candidate_pairs.add((a, b))

for license_number, companies in driller_companies.items():
    # Very mobile drillers can create noisy pairings.
    if len(companies) > 60:
        continue
    for a, b in combinations(sorted(companies), 2):
        candidate_pairs.add((a, b))

results = []

for a, b in candidate_pairs:
    seq, jaccard = similarity(a, b)

    shared_drillers = company_drillers[a] & company_drillers[b]
    years_a = company_years[a]
    years_b = company_years[b]
    shared_years = years_a & years_b

    # Keep candidates with meaningful name similarity or corroborating
    # relationship evidence.
    if not (
        seq >= 0.62
        or (len(shared_drillers) >= 1 and jaccard >= 0.30)
        or (len(shared_drillers) >= 2 and seq >= 0.45)
    ):
        continue

    pa = profile_by_key[a]
    pb = profile_by_key[b]

    shared_counties = (
        set(pa["counties"].split(" | "))
        & set(pb["counties"].split(" | "))
    )

    if seq >= 0.88 and len(shared_drillers) >= 1:
        review_tier = "HIGH"
    elif seq >= 0.78 or (len(shared_drillers) >= 2 and jaccard >= 0.30):
        review_tier = "MEDIUM"
    else:
        review_tier = "LOW"

    results.append({
        "review_tier": review_tier,
        "company_a": a,
        "company_b": b,
        "sequence_similarity": round(seq, 4),
        "token_jaccard": round(jaccard, 4),
        "shared_driller_licenses": len(shared_drillers),
        "shared_license_examples": " | ".join(sorted(shared_drillers)[:15]),
        "shared_year_count": len(shared_years),
        "shared_years": " | ".join(sorted(shared_years)),
        "shared_county_count": len(shared_counties),
        "shared_county_examples": " | ".join(sorted(shared_counties)[:20]),
        "reports_a": pa["distinct_reports"],
        "reports_b": pb["distinct_reports"],
        "years_a": f'{pa["first_year"]}-{pa["last_year"]}',
        "years_b": f'{pb["first_year"]}-{pb["last_year"]}',
        "drillers_a": pa["distinct_driller_licenses"],
        "drillers_b": pb["distinct_driller_licenses"],
        "names_a": pa["reported_company_names"],
        "names_b": pb["reported_company_names"],
    })

results.sort(
    key=lambda r: (
        {"HIGH": 0, "MEDIUM": 1, "LOW": 2}[r["review_tier"]],
        -int(r["shared_driller_licenses"]),
        -float(r["sequence_similarity"]),
        -int(r["shared_year_count"]),
    )
)

fields = list(results[0].keys()) if results else []
with OUT.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fields)
    writer.writeheader()
    writer.writerows(results)

print("=" * 68)
print("COMPANY ALIAS CANDIDATE GENERATION")
print("=" * 68)
print(f"Company groups analyzed: {len(profile_by_key):,}")
print(f"Candidate pairs evaluated: {len(candidate_pairs):,}")
print(f"Candidate pairs retained: {len(results):,}")

for tier in ("HIGH", "MEDIUM", "LOW"):
    subset = [r for r in results if r["review_tier"] == tier]
    print(f"{tier} review candidates: {len(subset):,}")

print(f"\nSaved: {OUT}")
print("\nTOP 30 CANDIDATES")
for r in results[:30]:
    print(
        f'\n[{r["review_tier"]}] '
        f'{r["company_a"]}  <->  {r["company_b"]}'
    )
    print(
        f'  Name similarity: {r["sequence_similarity"]:.3f} | '
        f'Token overlap: {r["token_jaccard"]:.3f} | '
        f'Shared drillers: {r["shared_driller_licenses"]} | '
        f'Shared years: {r["shared_year_count"]}'
    )
