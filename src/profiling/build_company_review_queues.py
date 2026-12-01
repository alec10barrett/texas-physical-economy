import csv
from pathlib import Path

csv.field_size_limit(10_000_000)

BASE = Path("data/processed/industry_intelligence")
SOURCE = BASE / "company_alias_candidates.csv"

with SOURCE.open(encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

LEGAL_SUFFIXES = {
    "INC", "LLC", "LLP", "LP", "LTD",
    "CORP", "CORPORATION", "PLLC",
}

def legal_suffix(name):
    words = name.upper().split()
    return words[-1] if words and words[-1] in LEGAL_SUFFIXES else ""

def report_volume(row):
    return int(row["reports_a"]) + int(row["reports_b"])

def enrich(row):
    a, b = row["company_a"], row["company_b"]
    suffix_a, suffix_b = legal_suffix(a), legal_suffix(b)

    row["legal_suffix_a"] = suffix_a or "NONE"
    row["legal_suffix_b"] = suffix_b or "NONE"
    row["legal_suffix_conflict"] = (
        bool(suffix_a and suffix_b and suffix_a != suffix_b)
    )
    row["dba_flag"] = "DBA" in a.split() or "DBA" in b.split()
    row["combined_report_volume"] = report_volume(row)

    return row

rows = [enrich(r) for r in rows]

# Queue 1: lexical name similarity.
# Retain legal suffix conflicts and DBA cases, but flag them.
name_candidates = [
    r for r in rows
    if float(r["sequence_similarity"]) >= 0.95
]

def name_sort_key(r):
    return (
        r["legal_suffix_conflict"],
        r["dba_flag"],
        -float(r["sequence_similarity"]),
        -int(r["shared_driller_licenses"]),
        -int(r["combined_report_volume"]),
    )

name_candidates.sort(key=name_sort_key)

# Keep the full candidate population and a smaller first review batch.
name_path = BASE / "company_name_alias_candidates.csv"
review_path = BASE / "company_name_alias_review_batch_500.csv"

fields = list(name_candidates[0].keys()) if name_candidates else []

for path, subset in [
    (name_path, name_candidates),
    (review_path, name_candidates[:500]),
]:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(subset)

# Queue 2: shared-driller relationships where name similarity is lower.
# These are relationship leads, NOT alias candidates.
relationship_candidates = [
    r for r in rows
    if int(r["shared_driller_licenses"]) >= 2
    and float(r["sequence_similarity"]) < 0.90
]

relationship_candidates.sort(
    key=lambda r: (
        -int(r["shared_driller_licenses"]),
        -int(r["shared_year_count"]),
        -int(r["combined_report_volume"]),
    )
)

relationship_path = BASE / "company_shared_driller_relationships.csv"

relationship_fields = list(relationship_candidates[0].keys()) if relationship_candidates else []

with relationship_path.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=relationship_fields)
    writer.writeheader()
    writer.writerows(relationship_candidates)

print("=" * 68)
print("COMPANY REVIEW QUEUES")
print("=" * 68)

print(f"All source candidates: {len(rows):,}")
print(f"Name candidates >= 0.95: {len(name_candidates):,}")
print(f"  Legal suffix conflicts: {sum(r['legal_suffix_conflict'] for r in name_candidates):,}")
print(f"  DBA-flagged pairs: {sum(r['dba_flag'] for r in name_candidates):,}")
print(f"  With shared drillers: {sum(int(r['shared_driller_licenses']) > 0 for r in name_candidates):,}")
print(f"First review batch: {min(500, len(name_candidates)):,}")
print(f"Relationship candidates: {len(relationship_candidates):,}")

print("\nSaved:")
print(name_path)
print(review_path)
print(relationship_path)

print("\nFIRST 30 NAME REVIEW CANDIDATES")
for r in name_candidates[:30]:
    print(
        f'\n{r["company_a"]} <-> {r["company_b"]}'
        f'\n  Similarity: {r["sequence_similarity"]}'
        f' | Shared drillers: {r["shared_driller_licenses"]}'
        f' | Suffix conflict: {r["legal_suffix_conflict"]}'
        f' | DBA: {r["dba_flag"]}'
    )

print("\nTOP 20 SHARED-DRILLER RELATIONSHIPS")
for r in relationship_candidates[:20]:
    print(
        f'\n{r["company_a"]} <-> {r["company_b"]}'
        f'\n  Shared drillers: {r["shared_driller_licenses"]}'
        f' | Similarity: {r["sequence_similarity"]}'
        f' | Shared years: {r["shared_year_count"]}'
    )
