import csv
from collections import defaultdict
from pathlib import Path

BASE = Path("data/processed/industry_intelligence")

MEMBERS_FILE = BASE / "company_name_family_members.csv"
EVIDENCE_FILE = BASE / "company_name_family_evidence.csv"
BRIDGES_FILE = BASE / "company_name_family_bridge_edges.csv"

OUT_CORE_SUMMARY = BASE / "company_alias_cores.csv"
OUT_CORE_MEMBERS = BASE / "company_alias_core_members.csv"
OUT_ATTACHMENTS = BASE / "company_alias_candidate_attachments.csv"
OUT_REVIEW = BASE / "company_alias_review_queue.csv"
OUT_EDGES = BASE / "company_alias_graph_edges.csv"


def read_csv(path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def pair_key(a, b):
    return tuple(sorted((a.strip(), b.strip())))


def to_int(value, default=0):
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return default


def to_float(value, default=0.0):
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def connected_components(nodes, edges):
    """Return deterministic connected components for an undirected graph."""
    adjacency = {node: set() for node in nodes}

    for a, b in edges:
        adjacency[a].add(b)
        adjacency[b].add(a)

    visited = set()
    components = []

    for start in sorted(nodes):
        if start in visited:
            continue

        stack = [start]
        visited.add(start)
        component = []

        while stack:
            node = stack.pop()
            component.append(node)

            for neighbor in sorted(adjacency[node], reverse=True):
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)

        components.append(sorted(component))

    components.sort(key=lambda c: (-len(c), c[0]))
    return components


def main():
    print("=" * 72)
    print("BRIDGE-AWARE COMPANY ALIAS CORES")
    print("=" * 72)

    members = read_csv(MEMBERS_FILE)
    evidence = read_csv(EVIDENCE_FILE)
    bridges = read_csv(BRIDGES_FILE)

    print(f"Original family members: {len(members):,}")
    print(f"Original evidence edges: {len(evidence):,}")
    print(f"Audited bridge edges: {len(bridges):,}")

    # ---------------------------------------------------------
    # Build family membership and original edge lookup.
    # ---------------------------------------------------------

    family_nodes = defaultdict(set)
    member_lookup = {}

    for row in members:
        family = row["family_id"]
        company = row["company_key"]

        family_nodes[family].add(company)
        member_lookup[(family, company)] = row

    edge_lookup = {}
    family_edges = defaultdict(list)

    for row in evidence:
        family = row["family_id"]
        a = row["company_a"]
        b = row["company_b"]
        key = (family, pair_key(a, b))

        if key in edge_lookup:
            raise ValueError(f"Duplicate evidence edge: {key}")

        edge_lookup[key] = row
        family_edges[family].append(row)

    # ---------------------------------------------------------
    # Validate and index bridge edges.
    # ---------------------------------------------------------

    bridge_keys = set()
    family_bridge_keys = defaultdict(set)

    for row in bridges:
        family = row["family_id"]
        a = row["company_a"]
        b = row["company_b"]
        key = (family, pair_key(a, b))

        if key not in edge_lookup:
            raise ValueError(
                "Bridge edge missing from evidence graph: "
                f"{family}: {a} <-> {b}"
            )

        if key in bridge_keys:
            raise ValueError(f"Duplicate bridge edge: {key}")

        bridge_keys.add(key)
        family_bridge_keys[family].add(key[1])

    # ---------------------------------------------------------
    # Remove bridges and compute conservative alias cores.
    # ---------------------------------------------------------

    company_to_core = {}
    core_summaries = []
    core_member_rows = []

    for family in sorted(family_nodes):
        nodes = family_nodes[family]
        all_edges = family_edges[family]

        retained_edges = []

        for row in all_edges:
            key = pair_key(row["company_a"], row["company_b"])
            if key not in family_bridge_keys[family]:
                retained_edges.append((row["company_a"], row["company_b"]))

        components = connected_components(nodes, retained_edges)

        for component_number, component in enumerate(components, start=1):
            core_id = f"{family}_CORE{component_number:03d}"

            core_reports = sum(
                to_int(member_lookup[(family, name)]["distinct_reports"])
                for name in component
            )

            core_drillers = set()
            first_years = []
            last_years = []

            for name in component:
                row = member_lookup[(family, name)]
                company_to_core[(family, name)] = core_id

                if row.get("first_year"):
                    first_years.append(row["first_year"])

                if row.get("last_year"):
                    last_years.append(row["last_year"])

                core_member_rows.append({
                    "family_id": family,
                    "core_id": core_id,
                    "company_key": name,
                    "distinct_reports": row["distinct_reports"],
                    "distinct_driller_licenses": row["distinct_driller_licenses"],
                    "first_year": row["first_year"],
                    "last_year": row["last_year"],
                    "reported_company_names": row["reported_company_names"],
                    "core_member_count": len(component),
                })

            # Count unique driller licenses from the edge evidence.
            # This is not reconstructed by summing member-level counts.
            core_edges = [
                row for row in all_edges
                if row["company_a"] in component
                and row["company_b"] in component
            ]

            core_summaries.append({
                "family_id": family,
                "core_id": core_id,
                "core_member_count": len(component),
                "retained_internal_edge_count": len(core_edges),
                "removed_bridge_edge_count_for_family": len(
                    family_bridge_keys[family]
                ),
                "summed_member_report_count": core_reports,
                "first_observed_year": min(first_years) if first_years else "",
                "last_observed_year": max(last_years) if last_years else "",
                "company_keys": " || ".join(component),
                "core_interpretation": (
                    "MULTI_NAME_CANDIDATE_CORE"
                    if len(component) > 1
                    else "SINGLETON_AFTER_BRIDGE_REMOVAL"
                ),
            })

    # ---------------------------------------------------------
    # Create bridge attachment and review rows.
    # ---------------------------------------------------------

    attachment_rows = []
    review_rows = []

    for bridge in bridges:
        family = bridge["family_id"]
        a = bridge["company_a"]
        b = bridge["company_b"]

        core_a = company_to_core[(family, a)]
        core_b = company_to_core[(family, b)]

        if core_a == core_b:
            raise ValueError(
                "A removed bridge edge still connects nodes in the same core: "
                f"{family}: {a} <-> {b}"
            )

        evidence_row = edge_lookup[(family, pair_key(a, b))]

        member_count = to_int(bridge.get("family_member_count"))
        similarity = to_float(bridge.get("similarity"))
        shared_drillers = to_int(bridge.get("shared_drillers"))
        shared_years = to_int(bridge.get("shared_years"))

        row = {
            "family_id": family,
            "company_a": a,
            "company_b": b,
            "core_a": core_a,
            "core_b": core_b,
            "similarity": bridge["similarity"],
            "shared_drillers": bridge["shared_drillers"],
            "shared_years": bridge["shared_years"],
            "family_member_count": member_count,
            "reports_a": evidence_row.get("reports_a", ""),
            "reports_b": evidence_row.get("reports_b", ""),
            "legal_suffix_a": evidence_row.get("legal_suffix_a", ""),
            "legal_suffix_b": evidence_row.get("legal_suffix_b", ""),
            "legal_suffix_conflict": evidence_row.get(
                "legal_suffix_conflict", ""
            ),
            "dba_flag": evidence_row.get("dba_flag", ""),
            "token_jaccard": evidence_row.get("token_jaccard", ""),
            "shared_county_count": evidence_row.get(
                "shared_county_count", ""
            ),
        }

        attachment_rows.append(row.copy())

        # Simple review-priority score. This is a sorting aid,
        # not a probability that two names represent one entity.
        priority_score = (
            member_count * 2
            + min(to_int(evidence_row.get("reports_a")), 10000) / 1000
            + min(to_int(evidence_row.get("reports_b")), 10000) / 1000
            + shared_drillers * 3
            + shared_years
            + similarity * 10
        )

        if row["legal_suffix_conflict"].lower() == "true":
            priority = "HIGH_LEGAL_ENTITY_RISK"
        elif row["dba_flag"].lower() == "true":
            priority = "HIGH_DBA_REVIEW"
        elif shared_drillers == 0:
            priority = "REVIEW_NO_SHARED_DRILLERS"
        elif similarity >= 0.97 and shared_drillers >= 1:
            priority = "LIKELY_SPELLING_VARIANT"
        else:
            priority = "MANUAL_REVIEW"

        review_rows.append({
            **row,
            "priority_score": round(priority_score, 2),
            "review_priority": priority,
            "review_decision": "",
            "review_notes": "",
        })

    # ---------------------------------------------------------
    # Preserve every original edge with its new classification.
    # ---------------------------------------------------------

    graph_edge_rows = []

    for row in evidence:
        family = row["family_id"]
        a = row["company_a"]
        b = row["company_b"]
        key = (family, pair_key(a, b))

        is_bridge = key in bridge_keys
        core_a = company_to_core[(family, a)]
        core_b = company_to_core[(family, b)]

        graph_edge_rows.append({
            **row,
            "is_bridge": is_bridge,
            "core_a": core_a,
            "core_b": core_b,
            "same_core_after_bridge_removal": core_a == core_b,
            "edge_interpretation": (
                "CANDIDATE_ATTACHMENT"
                if is_bridge
                else "RETAINED_CORE_EVIDENCE"
            ),
        })

    # ---------------------------------------------------------
    # Sort and write outputs.
    # ---------------------------------------------------------

    core_summaries.sort(
        key=lambda r: (
            -r["core_member_count"],
            -r["summed_member_report_count"],
            r["core_id"],
        )
    )

    attachment_rows.sort(
        key=lambda r: (
            -r["family_member_count"],
            -to_int(r["reports_a"]) - to_int(r["reports_b"]),
            -to_float(r["similarity"]),
        )
    )

    review_rows.sort(
        key=lambda r: (
            0 if r["review_priority"] in (
                "HIGH_LEGAL_ENTITY_RISK", "HIGH_DBA_REVIEW"
            ) else 1,
            -r["priority_score"],
        )
    )

    write_csv(
        OUT_CORE_SUMMARY,
        core_summaries,
        list(core_summaries[0].keys()) if core_summaries else [],
    )

    write_csv(
        OUT_CORE_MEMBERS,
        core_member_rows,
        list(core_member_rows[0].keys()) if core_member_rows else [],
    )

    write_csv(
        OUT_ATTACHMENTS,
        attachment_rows,
        list(attachment_rows[0].keys()) if attachment_rows else [],
    )

    write_csv(
        OUT_REVIEW,
        review_rows,
        list(review_rows[0].keys()) if review_rows else [],
    )

    write_csv(
        OUT_EDGES,
        graph_edge_rows,
        list(graph_edge_rows[0].keys()) if graph_edge_rows else [],
    )

    # ---------------------------------------------------------
    # Validation and summary.
    # ---------------------------------------------------------

    total_members = sum(len(nodes) for nodes in family_nodes.values())
    assigned_members = len(company_to_core)
    bridge_free_edges = len(evidence) - len(bridges)

    multi_name_cores = sum(
        1 for row in core_summaries if row["core_member_count"] > 1
    )
    singleton_cores = sum(
        1 for row in core_summaries if row["core_member_count"] == 1
    )

    print("\n" + "=" * 72)
    print("BUILD SUMMARY")
    print("=" * 72)
    print(f"Original families: {len(family_nodes):,}")
    print(f"Original company keys: {total_members:,}")
    print(f"Company keys assigned to cores: {assigned_members:,}")
    print(f"Original evidence edges: {len(evidence):,}")
    print(f"Bridge edges removed: {len(bridges):,}")
    print(f"Retained edges: {bridge_free_edges:,}")
    print(f"New alias cores: {len(core_summaries):,}")
    print(f"Multi-name candidate cores: {multi_name_cores:,}")
    print(f"Singleton cores: {singleton_cores:,}")
    print(f"Candidate bridge attachments: {len(attachment_rows):,}")

    print("\nLargest candidate cores:")
    for row in core_summaries[:20]:
        print(
            f"{row['core_id']} | "
            f"{row['core_member_count']} names | "
            f"{row['summed_member_report_count']:,} summed reports"
        )
        print(f"  {row['company_keys']}")

    print("\nReview priority counts:")
    priority_counts = defaultdict(int)
    for row in review_rows:
        priority_counts[row["review_priority"]] += 1

    for priority, count in sorted(priority_counts.items()):
        print(f"  {priority}: {count:,}")

    print("\nSaved outputs:")
    for path in (
        OUT_CORE_SUMMARY,
        OUT_CORE_MEMBERS,
        OUT_ATTACHMENTS,
        OUT_REVIEW,
        OUT_EDGES,
    ):
        print(f"  {path}")

    if total_members != assigned_members:
        raise ValueError("Not every original company key received a core.")

    if len(attachment_rows) != len(bridges):
        raise ValueError("Bridge attachment count does not match bridge count.")

    print("\nValidation passed.")


if __name__ == "__main__":
    main()
