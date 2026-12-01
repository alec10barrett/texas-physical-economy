"""Verify the cited Texas state water rules and normalize them for the
feasibility engine.

Input:  data/raw/external/state_rules/texas_state_water_rules.json and the
        saved source pages in state_rules/src/ (Texas Administrative Code
        sections via Cornell LII; statutes from tcss.legis.texas.gov).
Output: data/processed/state_rules/state_rules_normalized.json
        data/processed/state_rules/state_rules_audit.csv

Every quote is re-checked against text extracted here from the saved source
files. If any quote a normalized value depends on fails, the build stops.

Run:
  python src/profiling/build_state_rules.py
"""

import html as html_lib
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/state_rules"
OUT = ROOT / "data/processed/state_rules"


def normalize(text):
    text = html_lib.unescape(text or "")
    for a, b in [("’", "'"), ("‘", "'"), ("“", '"'),
                 ("”", '"'), ("–", "-"), ("—", "-"),
                 ("§", "§"), ("\xa0", " ")]:
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).strip().lower()


def page_text(path):
    raw = path.read_text(errors="ignore")
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return normalize(raw)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data = json.loads((RAW / "texas_state_water_rules.json").read_text())
    sources = {s["id"]: s for s in data["sources"]}
    texts = {sid: page_text(RAW / s["local_file"])
             for sid, s in sources.items()}

    audit = []

    def check(label, quote, source_id):
        ok = bool(quote) and normalize(quote) in texts.get(source_id, "")
        audit.append({"item": label, "source": source_id, "verified": ok,
                      "quote": quote})
        return ok

    fields = data["fields"]
    for name, field in fields.items():
        if name == "community_groundwater_capacity":
            for tier in field["tiers"]:
                check(f"capacity {tier['connections']}", tier["quote"],
                      tier.get("source_id") or field["source_id"])
        elif field and field.get("quote"):
            check(name, field["quote"], field["source_id"])
            for extra in field.get("extra_quotes", []) or []:
                if isinstance(extra, dict):
                    check(f"{name} (extra)", extra.get("quote"),
                          extra.get("source_id", field["source_id"]))

    audit_df = pd.DataFrame(audit)
    audit_df.to_csv(OUT / "state_rules_audit.csv", index=False)
    failed = audit_df[~audit_df["verified"]]
    print(f"State rule quotes verified: {int(audit_df['verified'].sum())} of "
          f"{len(audit_df)}")
    if not failed.empty:
        print(failed[["item", "source"]].to_string(index=False))
        raise SystemExit("Unverified quotes: fix the source data first.")

    pws = fields["pws_definition"]
    tiers_raw = {t["citation"][-3:]: t for t in
                 fields["community_groundwater_capacity"]["tiers"]}

    def tier(code, lo, hi, gpm_key="well_capacity_gpm_per_conn"):
        t = tiers_raw[code]
        n = t["numbers"]
        return {
            "label": t["connections"], "min_connections": lo,
            "max_connections": hi,
            "gpm_per_connection": n[gpm_key],
            "min_wells": n.get("wells_required_min") or 1,
            "storage_gal_per_connection": n.get("total_storage_gal_per_conn"),
            "pressure_tank_gal_per_connection": (
                n.get("pressure_tank_gal_per_conn")
                or n.get("pressure_tank_gal_per_conn_alternative")),
            "elevated_storage_gal_per_connection": n.get(
                "elevated_storage_gal_per_conn"),
            "cite": t["citation"],
        }

    # Single-family subdivisions: tiers (A) [smallest system, no ground
    # storage], (C) and (D). Tier (B) is the <50-connection alternative with
    # ground storage; (E)/(F) are mobile home parks and apartments.
    capacity_tiers = [tier("(A)", 0, 49), tier("(C)", 50, 250),
                      tier("(D)", 251, None)]
    alt_small = tier("(B)", 0, 49)

    private = fields["private_well_location_standards"]["numbers"]
    plans = fields["plans_approval"]
    ccn = fields["ccn_requirement"]
    platting = fields["platting_certification"]
    plat_n = platting["numbers"]

    normalized = {
        "pws_min_connections": pws["numbers"]["min_service_connections"],
        "pws_min_persons": pws["numbers"]["min_individuals_served"],
        "pws_cite": pws["citation"],
        "capacity_tiers": capacity_tiers,
        "capacity_alternative_small_with_storage": alt_small,
        "private_well_property_line_ft": private.get("property_line_ft"),
        "private_well_septic_field_ft": private.get(
            "septic_absorption_field_or_spray_area_ft"),
        "private_well_contamination_ft": private.get(
            "concentrated_contamination_ft"),
        "private_well_cite": fields["private_well_location_standards"][
            "citation"],
        "plans_text": (
            "A new public water system can't be built until TCEQ approves "
            "engineered plans (submitted at least "
            f"{plans['numbers'].get('plan_submittal_lead_days', 30)} days "
            "ahead) and, for most new systems, a business plan. Inside a "
            "city's extraterritorial jurisdiction or within "
            f"{plans['numbers'].get('distance_to_other_provider_miles', 0.5)} "
            "mile of another provider, you must first show you asked that "
            "provider for service."),
        "plans_cite": plans["citation"],
        "ccn_text": (
            "Investor-owned utilities and water supply corporations need a "
            "PUC certificate of convenience and necessity (CCN). Small "
            "systems with fewer than "
            f"{ccn['numbers'].get('exemption_max_potential_connections_exclusive', 15)} "
            "potential connections that meet the other conditions are "
            "exempt; cities and districts don't need one."),
        "ccn_cite": ccn["citation"],
        "platting_text": (
            "If the county requires it, the plat needs a licensed engineer's "
            "or geoscientist's certification that groundwater is adequate "
            "for full build-out over 10 and 30 years, with an aquifer test "
            f"of at least {plat_n.get('min_aquifer_test_hours', 24)} hours. "
            "The county may waive it for the Gulf Coast or Carrizo-Wilcox "
            f"aquifers or for {plat_n.get('waiver_max_parts', 10)} or fewer "
            "lots."),
        "platting_cite": platting["citation"],
        "platting_waiver_max_lots": plat_n.get("waiver_max_parts"),
        "sources": [
            {"title": s.get("title"), "url": s.get("url"),
             "as_of": s.get("as_of")} for s in data["sources"]
        ],
        "source_note": (
            "Texas Administrative Code text from Cornell LII (a secondary "
            "copy; the Secretary of State's viewer can't be scripted); "
            "statutes from the Texas Legislature (tcss.legis.texas.gov)."),
        "retrieved_at_utc": data.get("retrieved_at_utc"),
    }
    (OUT / "state_rules_normalized.json").write_text(
        json.dumps(normalized, indent=2))
    print("Wrote", OUT / "state_rules_normalized.json")


if __name__ == "__main__":
    main()
