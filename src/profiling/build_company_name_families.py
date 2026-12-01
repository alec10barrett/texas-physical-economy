import csv
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

BASE = Path("data/processed/industry_intelligence")

def read_csv(filename):
    with (BASE / filename).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

profiles = read_csv("company_profiles.csv")
candidates = read_csv("company_name_alias_candidates.csv")
relationships = read_csv("driller_company_relationships.csv")

profile_map = {r["company_key"]: r for r in profiles}

# Union-find: group names connected by high-similarity candidate edges.
parent = {key: key for key in profile_map}

def find(x):
    if parent[x] != x:
        parent[x] = find(parent[x])
    return parent[x]

def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[max(ra, rb)] = min(ra, rb)

for r in candidates:
    union(r["company_a"], r["company_b"])

components = defaultdict(set)
for key in profile_map:
    components[find(key)].add(key)

families = [
    sorted(members)
    for members in components.values()
    if len(members) > 1
]

families.sort(
    key=lambda members: (
        -sum(int(profile_map[m]["distinct_reports"]) for m in members),
        -len(members),
        members[0],
    )
)

family_for = {}
for i, members in enumerate(families, start=1):
    family_id = f"FAM{i:04d}"
    for member in members:
        family_for[member] = family_id

# Pairwise evidence belonging to each family.
family_edges = defaultdict(list)
for r in candidates:
    family_id = family_for.get(r["company_a"])
    if family_id and family_id == family_for.get(r["company_b"]):
        family_edges[family_id].append(r)

# Driller evidence by company.
company_drillers = defaultdict(set)
for r in relationships:
    if r["driller_license_number"]:
        company_drillers[r["company_key"]].add(r["driller_license_number"])

family_rows = []
member_rows = []
edge_rows = []

for members in families:
    family_id = family_for[members[0]]
    edges = family_edges[family_id]

    reports = sum(
        int(profile_map[m]["distinct_reports"])
        for m in members
    )

    all_drillers = set()
    for member in members:
        all_drillers.update(company_drillers[member])

    degrees = defaultdict(int)
    for edge in edges:
        degrees[edge["company_a"]] += 1
        degrees[edge["company_b"]] += 1

    weakly_connected = [
        m for m in members
        if degrees[m] == 1 and len(members) > 2
    ]

    family_rows.append({
        "family_id": family_id,
        "member_count": len(members),
        "pairwise_edge_count": len(edges),
        "summed_report_count": reports,
        "distinct_driller_licenses_across_members": len(all_drillers),
        "min_edge_similarity": min(
            float(e["sequence_similarity"]) for e in edges
        ),
        "max_edge_similarity": max(
            float(e["sequence_similarity"]) for e in edges
        ),
        "weakly_connected_member_count": len(weakly_connected),
        "weakly_connected_members": " | ".join(weakly_connected),
        "review_priority": (
            "REVIEW_CHAINING"
            if len(members) >= 5 or weakly_connected
            else "REVIEW"
        ),
        "member_names": " || ".join(members),
    })

    for member in members:
        p = profile_map[member]
        member_rows.append({
            "family_id": family_id,
            "company_key": member,
            "distinct_reports": p["distinct_reports"],
            "distinct_driller_licenses": p["distinct_driller_licenses"],
            "first_year": p["first_year"],
            "last_year": p["last_year"],
            "reported_company_names": p["reported_company_names"],
        })

    for edge in edges:
        edge_rows.append({
            "family_id": family_id,
            **edge,
        })

def write_rows(filename, rows):
    path = BASE / filename
    if not rows:
        print(f"No rows to write: {path}")
        return

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Saved {len(rows):,} rows: {path}")

write_rows("company_name_families.csv", family_rows)
write_rows("company_name_family_members.csv", member_rows)
write_rows("company_name_family_evidence.csv", edge_rows)

print("\n" + "=" * 68)
print("COMPANY NAME FAMILY SUMMARY")
print("=" * 68)
print(f"Original company keys: {len(profile_map):,}")
print(f"Candidate families: {len(families):,}")
print(f"Company keys in families: {len(family_for):,}")
print(f"Singleton company keys: {len(profile_map) - len(family_for):,}")

print("\nLargest families:")
for r in family_rows[:30]:
    print(
        f'\n{r["family_id"]} | {r["member_count"]} names | '
        f'{int(r["summed_report_count"]):,} reports | '
        f'{r["pairwise_edge_count"]} edges | '
        f'min similarity {float(r["min_edge_similarity"]):.3f}'
    )
    print(f'  {r["member_names"]}')
    if r["weakly_connected_members"]:
        print(f'  Weak links: {r["weakly_connected_members"]}')
