
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

INPUT = ROOT / "data/processed/company_entity_resolution/company_name_registry.csv"
OUTPUT = ROOT / "data/processed/company_entity_resolution/company_display_names.csv"

df = pd.read_csv(INPUT)

# Keep one display name for each confirmed formatting group.
# Leave identity-review and punctuation-review groups unchanged for now.
df["display_company_name"] = df["raw_company_name"]

safe = df["recommendation"].eq("formatting_candidate")
df.loc[safe, "display_company_name"] = df.loc[
    safe, "proposed_canonical_name"
]

# Explicitly accept the WEST / W.E.S.T. Drilling relationship.
west = df["raw_company_name"].str.contains(
    r"^\s*W\.?\s*E\.?\s*S\.?\s*T\.?\s+Drilling\s*$",
    case=False,
    na=False,
)
df.loc[west, "display_company_name"] = "WEST Drilling"

# Keep the mapping small and preserve original names.
result = df[[
    "raw_company_name",
    "display_company_name",
    "recommendation",
    "distinct_reports",
]].drop_duplicates()

result.to_csv(OUTPUT, index=False)

print(f"Saved: {OUTPUT}")
print(f"Raw names: {result['raw_company_name'].nunique():,}")
print(f"Display names: {result['display_company_name'].nunique():,}")
print(f"Names consolidated: {(
    result['raw_company_name'] != result['display_company_name']
).sum():,}")
