"""Resolve reported company names to entities using outside evidence.

Every merge records why. Merges happen only on:
  reviewed      the project's reviewed display-name table
  name_key      identical after case, punctuation, '&', parentheticals and
                trailing legal suffixes are ignored
  taxpayer      both names match the same Texas Comptroller taxpayer number
  same_driller  a similar spelling (key similarity >= 0.85) filed by the same
                licensed driller in overlapping years as the established name
  tdlr          a similar spelling filed by drillers that TDLR lists as
                registered to the established name's business

Similar spelling alone never merges anything (project rule: no silent fuzzy
merges). Pairs with shared drillers that don't meet these rules go to a
review queue with their evidence.

Inputs:
  data/processed/company_entity_resolution/company_display_names.csv
  data/processed/map/business/report_business_links.csv
  SDRDownload/SDRDownload/WellData.txt   (driller business city, for ties)
  data/raw/external/comptroller_franchise/active_franchise_taxpayers.csv.gz
  data/raw/tdlr_water_well_licenses_*.json

Outputs (data/processed/company_entity_resolution/):
  company_entities.csv            raw name -> entity, taxpayer link, evidence
  entity_summary.csv              one row per entity
  entity_review_queue.csv         unresolved pairs with evidence
  entity_resolution_summary.json

Run:
  python src/profiling/build_company_entities.py
"""

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from matching.names import (  # noqa: E402
    best_display_name,
    company_key,
    name_parts,
)

ER = ROOT / "data/processed/company_entity_resolution"
DISPLAY = ER / "company_display_names.csv"
LINKS = ROOT / "data/processed/map/business/report_business_links.csv"
WELLDATA = ROOT / "SDRDownload/SDRDownload/WellData.txt"
TAXPAYERS = (ROOT / "data/raw/external/comptroller_franchise/"
             "active_franchise_taxpayers.csv.gz")
TDLR_GLOB = "tdlr_water_well_licenses_*.json"

SIMILARITY = 0.85
# A name with its own exact taxpayer match and at least this many reports
# is treated as a distinct legal entity: it can't merge into a group that
# holds a different taxpayer. Smaller variants (often typos that happen to
# match some other registered business) may still merge, and lose that
# conflicting taxpayer link.
STRONG_TAXPAYER_REPORTS = 10
YEAR_SLACK = 1
stats = Counter()


class UnionFind:
    """Union-find that refuses to join two groups holding different
    'strong' taxpayer numbers (distinct legal entities)."""

    def __init__(self):
        self.parent = {}
        self.taxpayers = {}  # root -> set of strong taxpayer numbers

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def conflicts(self, a, b):
        ta = self.taxpayers.get(self.find(a), set())
        tb = self.taxpayers.get(self.find(b), set())
        return bool(ta and tb and not (ta & tb))

    def union(self, a, b, force=False):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if not force and self.conflicts(ra, rb):
            return False
        self.parent[rb] = ra
        self.taxpayers[ra] = (self.taxpayers.get(ra, set())
                              | self.taxpayers.pop(rb, set()))
        return True


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio() >= SIMILARITY


def main():
    names = pd.read_csv(DISPLAY)
    names["display"] = names["display_company_name"].fillna(
        names["raw_company_name"]
    )
    reports = dict(zip(names["raw_company_name"], names["distinct_reports"]))
    raw_names = names["raw_company_name"].tolist()
    stats["raw_names"] = len(raw_names)

    uf = UnionFind()
    evidence = defaultdict(set)  # raw name -> reasons it joined its entity
    blocked = []  # (a, b, reason) merges refused by taxpayer evidence

    def link(a, b, reason):
        if a == b:
            return
        before = uf.find(a) == uf.find(b)
        if uf.union(a, b, force=(reason == "reviewed")):
            if not before:
                stats[f"merges_{reason}"] += 1
            evidence[a].add(reason)
            evidence[b].add(reason)
        else:
            stats[f"blocked_{reason}"] += 1
            blocked.append((a, b, reason))

    # -----------------------------------------------------
    # COMPTROLLER TAXPAYER LINKS
    # -----------------------------------------------------
    print("Reading:", TAXPAYERS)
    taxpayers = pd.read_csv(TAXPAYERS, dtype=str)
    stats["taxpayers"] = len(taxpayers)
    taxpayers["key"] = taxpayers["taxpayer_name"].map(company_key)
    wanted = {company_key(part) for raw in names["display"]
              for part in name_parts(raw)}
    wanted.discard("")
    candidates = taxpayers[taxpayers["key"].isin(wanted)]
    by_key = candidates.groupby("key")

    print("Reading driller business cities:", WELLDATA)
    cities = pd.read_csv(
        WELLDATA, sep="|", dtype=str, quoting=3, encoding="latin-1",
        on_bad_lines="skip", usecols=["CompanyName", "DrillerCity"],
    ).dropna()
    city_of = (
        cities.assign(city=cities["DrillerCity"].str.strip().str.upper())
        .groupby("CompanyName")["city"]
        .agg(lambda s: Counter(s).most_common(1)[0][0])
        .to_dict()
    )

    taxpayer_of = {}  # raw name -> (taxpayer row, how matched)
    for raw, display in zip(names["raw_company_name"], names["display"]):
        for part in name_parts(display):
            key = company_key(part)
            if key not in by_key.groups:
                continue
            options = by_key.get_group(key)
            if len(options) == 1:
                taxpayer_of[raw] = (options.iloc[0], "exact_name")
                break
            city = city_of.get(raw)
            same_city = options[options["taxpayer_city"].str.upper() == city]
            if len(same_city) == 1:
                taxpayer_of[raw] = (same_city.iloc[0], "name_and_city")
                break
            stats["taxpayer_ambiguous_names"] += 1
    stats["raw_names_with_taxpayer"] = len(taxpayer_of)

    for raw in raw_names:
        uf.find(raw)
    for raw, (row, _) in taxpayer_of.items():
        if reports.get(raw, 0) >= STRONG_TAXPAYER_REPORTS:
            uf.taxpayers[uf.find(raw)] = {row["taxpayer_number"]}

    # 1. Reviewed display names.
    for display, group in names.groupby("display")["raw_company_name"]:
        members = group.tolist()
        for other in members[1:]:
            link(members[0], other, "reviewed")

    # 2. Identical matching keys.
    names["key"] = names["display"].map(company_key)
    for key, group in names.groupby("key")["raw_company_name"]:
        members = group.tolist()
        if key:
            for other in members[1:]:
                link(members[0], other, "name_key")

    # -----------------------------------------------------
    # DRILLER EVIDENCE from reports
    # -----------------------------------------------------
    print("Reading:", LINKS)
    links = pd.read_csv(LINKS, usecols=["company_name", "license_number",
                                        "year"], dtype=str)
    links = links.dropna(subset=["company_name", "license_number"])
    links = links[~links["license_number"].str.upper().isin(
        ["UNKNOWN", "N/A", "NA", "0", ""])]
    links["year"] = pd.to_numeric(links["year"], errors="coerce")
    license_years = (
        links.groupby(["company_name", "license_number"])["year"]
        .agg(["min", "max"]).reset_index()
    )
    by_license = defaultdict(list)  # license -> [(name, min, max)]
    for row in license_years.itertuples(index=False):
        by_license[row.license_number].append((row.company_name, row.min,
                                               row.max))

    # 3. Same licensed driller, similar spelling, overlapping years.
    key_of = dict(zip(names["raw_company_name"], names["key"]))
    for entries in by_license.values():
        if len(entries) < 2:
            continue
        for i, (a, a_lo, a_hi) in enumerate(entries):
            for b, b_lo, b_hi in entries[i + 1:]:
                ka, kb = key_of.get(a, ""), key_of.get(b, "")
                if not ka or not kb or ka == kb:
                    continue
                overlap = (a_lo <= b_hi + YEAR_SLACK
                           and b_lo <= a_hi + YEAR_SLACK)
                if overlap and similar(ka, kb):
                    link(a, b, "same_driller")

    # 4. TDLR: license registered to a business; similar report names join
    #    the name that matches the registered business.
    tdlr_files = sorted((ROOT / "data/raw").glob(TDLR_GLOB))
    if tdlr_files:
        tdlr = json.loads(tdlr_files[-1].read_text())["records"]
        registered = {
            r["license_number"]: company_key(r.get("business_name"))
            for r in tdlr if r.get("business_name")
        }
        stats["tdlr_licenses"] = len(registered)
        names_by_key = names.groupby("key")["raw_company_name"].first()
        for license_number, business_key in registered.items():
            anchor = names_by_key.get(business_key)
            if anchor is None:
                continue
            for name, _, _ in by_license.get(license_number, []):
                k = key_of.get(name, "")
                if k and k != business_key and similar(k, business_key):
                    link(anchor, name, "tdlr")

    # 5. Same taxpayer number.
    by_taxpayer = defaultdict(list)
    for raw, (row, _) in taxpayer_of.items():
        by_taxpayer[row["taxpayer_number"]].append(raw)
    for members in by_taxpayer.values():
        for other in members[1:]:
            link(members[0], other, "taxpayer")

    # -----------------------------------------------------
    # ENTITIES
    # -----------------------------------------------------
    names["entity_root"] = names["raw_company_name"].map(uf.find)
    groups = names.groupby("entity_root")
    entity_rows, member_rows = [], []
    for n, (_, group) in enumerate(
        sorted(groups, key=lambda g: -g[1]["distinct_reports"].sum())
    ):
        entity_id = f"ENT{n + 1:05d}"
        display_totals = group.groupby("display")["distinct_reports"].sum()
        entity_name = best_display_name(display_totals.to_dict())
        matched = [taxpayer_of[r] for r in group["raw_company_name"]
                   if r in taxpayer_of]
        # The taxpayer behind the most reports represents the entity.
        tp_votes = Counter()
        for r in group["raw_company_name"]:
            if r in taxpayer_of:
                tp_votes[taxpayer_of[r][0]["taxpayer_number"]] += reports[r]
        tp = None
        if tp_votes:
            best = tp_votes.most_common(1)[0][0]
            tp = next(m for m in matched if m[0]["taxpayer_number"] == best)
        entity_rows.append({
            "entity_id": entity_id,
            "entity_name": entity_name,
            "member_names": len(group),
            "distinct_reports": int(group["distinct_reports"].sum()),
            "taxpayer_number": tp[0]["taxpayer_number"] if tp else None,
            "legal_name": tp[0]["taxpayer_name"] if tp else None,
            "taxpayer_city": tp[0]["taxpayer_city"] if tp else None,
            "organization_type": (tp[0]["taxpayer_organizational_type"]
                                  if tp else None),
            "sos_file_number": (tp[0]["secretary_of_state_sos_or_coa_file_number"]
                                if tp else None),
            "sos_status_code": tp[0]["sos_status_code"] if tp else None,
            "taxpayer_match": tp[1] if tp else None,
            "distinct_taxpayers": len(tp_votes),
        })
        for raw in group["raw_company_name"]:
            member_rows.append({
                "raw_company_name": raw,
                "entity_id": entity_id,
                "entity_name": entity_name,
                "distinct_reports": reports[raw],
                "evidence": "; ".join(sorted(evidence.get(raw, []))) or
                            "single_name",
                "taxpayer_number": (
                    taxpayer_of[raw][0]["taxpayer_number"]
                    if raw in taxpayer_of and tp is not None
                    and taxpayer_of[raw][0]["taxpayer_number"]
                    == tp[0]["taxpayer_number"]
                    else None
                ),
                "conflicting_taxpayer_dropped": bool(
                    raw in taxpayer_of and tp is not None
                    and taxpayer_of[raw][0]["taxpayer_number"]
                    != tp[0]["taxpayer_number"]
                ),
            })

    entities = pd.DataFrame(entity_rows)
    members = pd.DataFrame(member_rows)
    entities.to_csv(ER / "entity_summary.csv", index=False)
    members.to_csv(ER / "company_entities.csv", index=False)

    # -----------------------------------------------------
    # REVIEW QUEUE: shared drillers, not merged
    # -----------------------------------------------------
    entity_of = dict(zip(members["raw_company_name"], members["entity_id"]))
    entity_info = entities.set_index("entity_id")
    pair_licenses = defaultdict(set)
    for license_number, entries in by_license.items():
        ents = {entity_of.get(n) for n, _, _ in entries} - {None}
        for a in ents:
            for b in ents:
                if a < b:
                    pair_licenses[(a, b)].add(license_number)
    queue = []
    for (a, b), licenses in pair_licenses.items():
        if len(licenses) < 2:
            continue
        ea, eb = entity_info.loc[a], entity_info.loc[b]
        tp_a, tp_b = ea["taxpayer_number"], eb["taxpayer_number"]
        if pd.notna(tp_a) and pd.notna(tp_b) and tp_a != tp_b:
            note = "different taxpayers: likely distinct legal entities"
        else:
            note = "no conflicting taxpayer evidence"
        queue.append({
            "entity_a": ea["entity_name"], "entity_b": eb["entity_name"],
            "shared_driller_licenses": len(licenses),
            "license_examples": " | ".join(sorted(licenses)[:5]),
            "name_similarity": round(SequenceMatcher(
                None, company_key(ea["entity_name"]),
                company_key(eb["entity_name"])).ratio(), 2),
            "taxpayer_a": tp_a, "taxpayer_b": tp_b,
            "reports_a": ea["distinct_reports"],
            "reports_b": eb["distinct_reports"],
            "note": note,
            "decision": "", "reviewer": "", "review_date": "",
        })
    seen_pairs = {(r["entity_a"], r["entity_b"]) for r in queue}
    for a_name, b_name, reason in blocked:
        ea = entity_info.loc[entity_of[a_name]]
        eb = entity_info.loc[entity_of[b_name]]
        pair = (ea["entity_name"], eb["entity_name"])
        if ea.name == eb.name or pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        queue.append({
            "entity_a": ea["entity_name"], "entity_b": eb["entity_name"],
            "shared_driller_licenses": len(pair_licenses.get(
                tuple(sorted((ea.name, eb.name))), [])),
            "license_examples": "",
            "name_similarity": round(SequenceMatcher(
                None, company_key(a_name), company_key(b_name)).ratio(), 2),
            "taxpayer_a": ea["taxpayer_number"],
            "taxpayer_b": eb["taxpayer_number"],
            "reports_a": ea["distinct_reports"],
            "reports_b": eb["distinct_reports"],
            "note": f"merge blocked ({reason}): names belong to different "
                    "Texas taxpayers",
            "decision": "", "reviewer": "", "review_date": "",
        })
    review = pd.DataFrame(queue)
    if not review.empty:
        review = review.sort_values(
            ["shared_driller_licenses", "name_similarity"], ascending=False
        )
    review.to_csv(ER / "entity_review_queue.csv", index=False)

    total_reports = entities["distinct_reports"].sum()
    verified = entities.loc[entities["taxpayer_number"].notna(),
                            "distinct_reports"].sum()
    stats.update({
        "entities": len(entities),
        "entities_with_taxpayer": int(entities["taxpayer_number"].notna()
                                      .sum()),
        "share_of_reports_taxpayer_verified": round(
            float(verified / total_reports), 3),
        "entities_with_multiple_taxpayers": int(
            (entities["distinct_taxpayers"] > 1).sum()),
        "review_queue_pairs": len(review),
    })
    summary = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "similarity_threshold": SIMILARITY,
        "stats": dict(stats),
    }
    (ER / "entity_resolution_summary.json").write_text(
        json.dumps(summary, indent=2, default=str)
    )
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
