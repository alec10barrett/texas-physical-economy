
import csv
from pathlib import Path
from collections import defaultdict

BASE = Path("data/processed/industry_intelligence")

MEMBERS_FILE = BASE / "company_alias_core_members.csv"
CORES_FILE = BASE / "company_alias_cores.csv"

OUTPUT_FILE = BASE / "company_alias_decision_queue.csv"

def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

members = read_csv(MEMBERS_FILE)
cores = read_csv(CORES_FILE)

core_lookup = {row["core_id"]: row for row in cores}

grouped = defaultdict(list)

for row in members:
    grouped[row["core_id"]].append(row)

queue = []

for core_id, rows in grouped.items():
    if len(rows) < 2:
        continue

    # Use the highest-report-volume name as the proposed
    # representative, not as an automatically accepted name.
    ranked = sorted(
        rows,
        key=lambda r: int(r["distinct_reports"]),
        reverse=True
    )

    proposed_canonical = ranked[0]["company_key"]
    core = core_lookup[core_id]

    for row in ranked:
        is_canonical = row["company_key"] == proposed_canonical

        queue.append({
            "family_id": row["family_id"],
            "candidate_core_id": core_id,
            "company_key": row["company_key"],
            "reported_company_names": row["reported_company_names"],
            "distinct_reports": row["distinct_reports"],
            "distinct_driller_licenses": row["distinct_driller_licenses"],
            "first_year": row["first_year"],
            "last_year": row["last_year"],
            "proposed_canonical_company_key": proposed_canonical,
            "is_proposed_canonical": is_canonical,
            "core_member_count": len(rows),

            # Fill these in during review.
            "decision": "",
            "relationship_type": "",
            "evidence_note": "",
            "reviewer": "",
            "review_date": "",
        })

queue.sort(
    key=lambda r: (
        -int(r["distinct_reports"]),
        r["candidate_core_id"],
        r["company_key"]
    )
)

fields = list(queue[0].keys())

with OUTPUT_FILE.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=fields)
    writer.writeheader()
    writer.writerows(queue)

print("=" * 70)
print("COMPANY ALIAS DECISION QUEUE")
print("=" * 70)
print(f"Multi-name cores: {sum(len(v) >= 2 for v in grouped.values()):,}")
print(f"Names requiring review: {len(queue):,}")
print(f"Output: {OUTPUT_FILE}")

print("\nLargest review candidates:")

for core_id, rows in sorted(
    grouped.items(),
    key=lambda item: -sum(
        int(r["distinct_reports"]) for r in item[1]
    )
)[:15]:
    if len(rows) < 2:
        continue

    ranked = sorted(
        rows,
        key=lambda r: int(r["distinct_reports"]),
        reverse=True
    )

    print(
        f"\n{core_id} | {len(rows)} names | "
        f"{sum(int(r['distinct_reports']) for r in rows):,} "
        "summed reports"
    )
    print(f"  Proposed canonical: {ranked[0]['company_key']}")
