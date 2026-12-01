
from pathlib import Path
import json
import re
import unicodedata

import pandas as pd


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]

INPUT = (
    ROOT
    / "data/processed/map/business/company_spatial_activity.csv"
)

OUTPUT_DIR = (
    ROOT
    / "data/processed/company_entity_resolution"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

GROUPS_OUTPUT = OUTPUT_DIR / "punctuation_company_groups.csv"
MEMBERS_OUTPUT = OUTPUT_DIR / "punctuation_company_group_members.csv"
SUMMARY_OUTPUT = OUTPUT_DIR / "punctuation_company_summary.json"


# ---------------------------------------------------------
# NORMALIZATION
# ---------------------------------------------------------

def normalize_company_name(value):
    if not value:
        return ""

    value = unicodedata.normalize("NFKC", str(value)).casefold()

    # Treat punctuation as a word separator, not something to delete.
    value = "".join(
        " " if unicodedata.category(char).startswith("P") else char
        for char in value
    )

    # Collapse whitespace and trim.
    value = re.sub(r"\s+", " ", value).strip()

    return value


# ---------------------------------------------------------
# LOAD DATA
# ---------------------------------------------------------

print("=" * 70)
print("PUNCTUATION-ONLY COMPANY ENTITY RESOLUTION")
print("=" * 70)

df = pd.read_csv(INPUT)

print("Input rows:", len(df))
print("Raw company names:", df["company_name"].nunique())


# ---------------------------------------------------------
# AGGREGATE EACH ORIGINAL NAME
# ---------------------------------------------------------

company_profiles = (
    df.groupby("company_name", as_index=False)
    .agg(
        distinct_reports=("distinct_reports", "sum"),
        county_count=("county", "nunique"),
        first_year=("year", "min"),
        last_year=("year", "max"),
    )
)

company_profiles["normalized_name"] = (
    company_profiles["company_name"]
    .apply(normalize_company_name)
)

company_profiles = company_profiles.dropna(
    subset=["normalized_name"]
)


# ---------------------------------------------------------
# BUILD NORMALIZATION GROUPS
# ---------------------------------------------------------

group_stats = (
    company_profiles
    .groupby("normalized_name")
    .agg(
        variant_count=("company_name", "nunique"),
        total_reports=("distinct_reports", "sum"),
        total_counties=("county_count", "max"),
        first_year=("first_year", "min"),
        last_year=("last_year", "max"),
    )
    .reset_index()
)

# Only groups containing multiple original names.
candidate_groups = group_stats[
    group_stats["variant_count"] > 1
].copy()

candidate_groups = candidate_groups.sort_values(
    ["total_reports", "variant_count"],
    ascending=[False, False],
)

# ---------------------------------------------------------
# BUILD GROUP MEMBERS
# ---------------------------------------------------------

members = company_profiles.merge(
    candidate_groups[["normalized_name", "total_reports"]],
    on="normalized_name",
    how="inner",
)

members = members.sort_values(
    ["total_reports", "normalized_name", "distinct_reports"],
    ascending=[False, True, False],
)

members = members[
    [
        "normalized_name",
        "total_reports",
        "company_name",
        "distinct_reports",
        "county_count",
        "first_year",
        "last_year",
    ]
]


# ---------------------------------------------------------
# BUILD GROUP SUMMARY
# ---------------------------------------------------------

variant_lists = (
    members.groupby("normalized_name")["company_name"]
    .apply(lambda x: " || ".join(sorted(x)))
    .rename("company_name_variants")
    .reset_index()
)

candidate_groups = candidate_groups.merge(
    variant_lists,
    on="normalized_name",
    how="left",
)

candidate_groups = candidate_groups[
    [
        "normalized_name",
        "variant_count",
        "total_reports",
        "total_counties",
        "first_year",
        "last_year",
        "company_name_variants",
    ]
]


# ---------------------------------------------------------
# SAVE OUTPUTS
# ---------------------------------------------------------

candidate_groups.to_csv(GROUPS_OUTPUT, index=False)
members.to_csv(MEMBERS_OUTPUT, index=False)

summary = {
    "raw_company_names": int(
        company_profiles["company_name"].nunique()
    ),
    "normalized_name_keys": int(
        company_profiles["normalized_name"].nunique()
    ),
    "punctuation_variant_groups": int(
        len(candidate_groups)
    ),
    "company_names_in_variant_groups": int(
        members["company_name"].nunique()
    ),
    "reports_in_variant_groups": int(
        candidate_groups["total_reports"].sum()
    ),
    "reports_all_companies": int(
        company_profiles["distinct_reports"].sum()
    ),
    "normalization_rules": [
        "Unicode NFKC",
        "case normalization",
        "punctuation removal",
        "whitespace collapse",
        "legal suffixes preserved",
        "symbols preserved",
    ],
    "outputs": {
        "groups": str(GROUPS_OUTPUT.relative_to(ROOT)),
        "members": str(MEMBERS_OUTPUT.relative_to(ROOT)),
    },
}

with open(SUMMARY_OUTPUT, "w") as f:
    json.dump(summary, f, indent=2)


# ---------------------------------------------------------
# REPORT
# ---------------------------------------------------------

print("\n" + "=" * 70)
print("NORMALIZATION RESULTS")
print("=" * 70)

for key, value in summary.items():
    if key not in ["outputs", "normalization_rules"]:
        print(f"{key}: {value}")

print("\n" + "=" * 70)
print("TOP 30 PUNCTUATION VARIANT GROUPS")
print("=" * 70)

print(
    candidate_groups.head(30)[
        [
            "variant_count",
            "total_reports",
            "company_name_variants",
        ]
    ].to_string(index=False)
)

print("\nOutputs:")
print(GROUPS_OUTPUT)
print(MEMBERS_OUTPUT)
print(SUMMARY_OUTPUT)
