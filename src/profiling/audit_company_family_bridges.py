import csv
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(10_000_000)

BASE = Path("data/processed/industry_intelligence")

def read_csv(filename):
    with (BASE / filename).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

families = read_csv("company_name_families.csv")
members = read_csv("company_name_family_members.csv")
edges = read_csv("company_name_family_evidence.csv")

members_by_family = defaultdict(set)
edges_by_family = defaultdict(list)

for r in members:
    members_by_family[r["family_id"]].add(r["company_key"])

for r in edges:
    edges_by_family[r["family_id"]].append(r)

def find_bridges(nodes, family_edges):
    adjacency = defaultdict(list)

    for i, edge in enumerate(family_edges):
        a, b = edge["company_a"], edge["company_b"]
        adjacency[a].append((b, i))
        adjacency[b].append((a, i))

    discovery = {}
    low = {}
    bridges = []
    clock = [0]

    def dfs(node, parent_edge=None):
        clock[0] += 1
        discovery[node] = low[node] = clock[0]

        for neighbor, edge_id in adjacency[node]:
            if edge_id == parent_edge:
                continue

            if neighbor not in discovery:
                dfs(neighbor, edge_id)
                low[node] = min(low[node], low[neighbor])

                if low[neighbor] > discovery[node]:
                    bridges.append(family_edges[edge_id])
            else:
                low[node] = min(low[node], discovery[neighbor])

    for node in nodes:
        if node not in discovery:
            dfs(node)

    return bridges

bridge_rows = []

for family in families:
    fid = family["family_id"]
    family_edges = edges_by_family[fid]
    nodes = members_by_family[fid]

    bridges = find_bridges(nodes, family_edges)

    for edge in bridges:
        bridge_rows.append({
            "family_id": fid,
            "company_a": edge["company_a"],
            "company_b": edge["company_b"],
            "similarity": edge["sequence_similarity"],
            "shared_drillers": edge["shared_driller_licenses"],
            "shared_years": edge["shared_year_count"],
            "family_member_count": family["member_count"],
        })

bridge_rows.sort(
    key=lambda r: (
        -int(r["family_member_count"]),
        float(r["similarity"]),
    )
)

out = BASE / "company_name_family_bridge_edges.csv"

with out.open("w", encoding="utf-8", newline="") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=list(bridge_rows[0].keys()) if bridge_rows else [
            "family_id", "company_a", "company_b", "similarity",
            "shared_drillers", "shared_years", "family_member_count"
        ]
    )
    writer.writeheader()
    writer.writerows(bridge_rows)

print("=" * 68)
print("FAMILY GRAPH BRIDGE AUDIT")
print("=" * 68)
print(f"Families: {len(families):,}")
print(f"Bridge edges: {len(bridge_rows):,}")
print(f"Families with bridges: {len(set(r['family_id'] for r in bridge_rows)):,}")
print(f"Saved: {out}")

print("\nBRIDGE EDGES IN LARGEST FAMILIES")
for r in bridge_rows[:60]:
    print(
        f'\n{r["family_id"]} ({r["family_member_count"]} members)'
        f'\n  {r["company_a"]} <-> {r["company_b"]}'
        f'\n  Similarity: {r["similarity"]}'
        f' | Shared drillers: {r["shared_drillers"]}'
        f' | Shared years: {r["shared_years"]}'
    )

print("\nFAMILY EDGE DENSITY")
for family in families[:20]:
    fid = family["family_id"]
    n = int(family["member_count"])
    edge_count = len(edges_by_family[fid])
    possible = n * (n - 1) / 2
    density = edge_count / possible if possible else 0

    print(
        f'{fid}: {n} members, {edge_count} edges, '
        f'density={density:.2f}, bridges='
        f'{sum(r["family_id"] == fid for r in bridge_rows)}'
    )
