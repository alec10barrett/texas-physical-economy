"""Sections of the Terms & sources > Methodology tab."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]


STATE_PATH = ROOT / "data/pipeline/state.json"


def freshness_rows(state, now=None):
    """[{Data set, Last refreshed, Status}] from the pipeline's state.
    Plain words: Current, Overdue, or a failed refresh that left the
    previous data in place."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    rows = []
    for entry in sorted((state.get("sources") or {}).values(),
                        key=lambda e: (e.get("tier", 9), e.get("name", ""))):
        last = entry.get("last_success")
        if not last:
            continue
        built = datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
        age = (now - built).total_seconds() / 86400
        failed = bool(entry.get("last_error")) and \
            entry.get("last_attempt", "") > last
        status = ("Last refresh failed; showing the previous data" if failed
                  else "Overdue for refresh"
                  if age > entry.get("max_age_days", 14) else "Current")
        rows.append({"Data set": entry.get("name", "?"),
                     "Last refreshed": built.strftime("%Y-%m-%d"),
                     "Status": status})
    return rows


def render_data_freshness():
    st.markdown("#### Data freshness")
    try:
        state = json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        state = {}
    rows = freshness_rows(state)
    if not rows:
        st.caption("These data sets refresh on a schedule. Their status "
                   "will appear here after the first scheduled refresh.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Each data set is checked against its source every night and "
               "rebuilt when the source changes. The dates on each check "
               "card show when that source was last updated.")


def render_district_coverage():
    """How many groundwater districts' rules Land check can apply."""
    rules_dir = ROOT / "data/processed/gcd_rules"
    summary_path = rules_dir / "coverage_summary.json"
    if not summary_path.exists():
        return
    summary = json.loads(summary_path.read_text())
    st.markdown("#### Groundwater district rules coverage")
    st.markdown(
        f"Land check applies verified, quoted district rules for "
        f"**{summary['covered']} of {summary['districts']} groundwater "
        f"districts ({summary['district_share']:.0%})**. Those districts "
        f"hold **{summary['well_share']:.0%}** of the water-supply wells "
        f"drilled inside districts since {summary['wells_since']}. For other "
        "districts, the report says the rules aren't in our dataset and "
        "lists the district's contact.")
    table = pd.read_csv(rules_dir / "coverage.csv")
    table = table.rename(columns={
        "district": "District", "covered": "Rules applied",
        "recent_supply_wells": f"Supply wells since {summary['wells_since']}",
        "priority": "Next to add"})
    with st.expander("All districts"):
        st.dataframe(table[["District", "Rules applied",
                            f"Supply wells since {summary['wells_since']}",
                            "Next to add"]],
                     hide_index=True, width="stretch")
