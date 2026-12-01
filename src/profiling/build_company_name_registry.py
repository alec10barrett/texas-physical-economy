
from pathlib import Path
import re
import unicodedata
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

INPUT = ROOT / "data/processed/map/business/company_spatial_activity.csv"
OUT_DIR = ROOT / "data/processed/company_entity_resolution"
OUT_DIR.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(INPUT)
df["company_name"] = df["company_name"].fillna("").astype(str).str.strip()
df = df[df["company_name"] != ""].copy()

def normalize_name(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    value = "".join(
        char for char in value
        if not unicodedata.category(char).startswith("P")
    )
    return " ".join(value.split())

df["normalized_name"] = df["company_name"].map(normalize_name)

# Aggregate each original source name across spatial activity rows.
names = (
    df.groupby(["company_name", "normalized_name"], as_index=False)
    .agg(
        distinct_reports=("distinct_reports", "sum"),
        county_count=("county", "nunique"),
        first_year=("year", "min"),
        last_year=("year", "max"),
    )
)

def punctuation_signature(value):
    # These characters can potentially change interpretation.
    return frozenset(re.findall(r"[/\\'’&_-]", value))

def has_initialism_risk(values):
    for value in values:
        if re.search(r"\b(?:[A-Za-z]\s*[.]\s*){2,}[A-Za-z]\b", value):
            return True
        if re.search(r"\b(?:[A-Za-z]\s+){2,}[A-Za-z]\b", value):
            return True
    return False

group_rows = []
registry_rows = []

for normalized_name, group in names.groupby("normalized_name"):
    group = group.sort_values(
        ["distinct_reports", "company_name"],
        ascending=[False, True]
    )

    variants = group["company_name"].tolist()
    variant_count = len(variants)
    total_reports = int(group["distinct_reports"].sum())

    canonical = variants[0]

    signatures = {punctuation_signature(v) for v in variants}
    punctuation_varies = len(signatures) > 1
    initialism_risk = has_initialism_risk(variants)

    if variant_count == 1:
        recommendation = "single_name"
        reason = "No alternate raw names"
    elif initialism_risk:
        recommendation = "identity_review"
        reason = "Possible acronym or initials"
    elif punctuation_varies:
        recommendation = "punctuation_review"
        reason = "Slash, apostrophe, hyphen, underscore, or ampersand varies"
    else:
        recommendation = "formatting_candidate"
        reason = "Differences appear limited to case, periods, commas, or spacing"

    group_rows.append({
        "normalized_name": normalized_name,
        "proposed_canonical_name": canonical,
        "variant_count": variant_count,
        "total_reports": total_reports,
        "total_counties": int(
            df[df["normalized_name"] == normalized_name]["county"].nunique()
        ),
        "first_year": group["first_year"].min(),
        "last_year": group["last_year"].max(),
        "recommendation": recommendation,
        "review_reason": reason,
        "review_status": "pending",
        "company_name_variants": " || ".join(variants),
    })

    for _, row in group.iterrows():
        registry_rows.append({
            "raw_company_name": row["company_name"],
            "normalized_name": normalized_name,
            "proposed_canonical_name": canonical,
            "distinct_reports": int(row["distinct_reports"]),
            "county_count": int(row["county_count"]),
            "first_year": row["first_year"],
            "last_year": row["last_year"],
            "variant_count": variant_count,
            "recommendation": recommendation,
            "review_status": "pending",
            "canonical_company_id": "",
            "normalization_method": "punctuation_case_whitespace",
        })

registry = pd.DataFrame(registry_rows)
review = pd.DataFrame(group_rows).sort_values(
    ["total_reports", "variant_count"],
    ascending=[False, False]
)

registry.to_csv(OUT_DIR / "company_name_registry.csv", index=False)
review.to_csv(OUT_DIR / "company_name_group_review.csv", index=False)

print("=" * 70)
print("COMPLETE COMPANY NAME REGISTRY")
print("=" * 70)
print(f"Source activity rows: {len(df):,}")
print(f"Raw company names: {names['company_name'].nunique():,}")
print(f"Normalized groups: {len(review):,}")
print(f"Multi-variant groups: {(review['variant_count'] > 1).sum():,}")
print(f"Single-name groups: {(review['variant_count'] == 1).sum():,}")
print(f"Formatting candidates: {(review['recommendation'] == 'formatting_candidate').sum():,}")
print(f"Punctuation review: {(review['recommendation'] == 'punctuation_review').sum():,}")
print(f"Identity review: {(review['recommendation'] == 'identity_review').sum():,}")

print("\nTOP 30 GROUPS")
print(review.head(30)[[
    "variant_count",
    "total_reports",
    "recommendation",
    "proposed_canonical_name",
    "review_reason",
]].to_string(index=False))

print("\nOutputs:")
print(OUT_DIR / "company_name_registry.csv")
print(OUT_DIR / "company_name_group_review.csv")
