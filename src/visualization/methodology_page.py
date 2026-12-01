"""Sections of the Terms & sources > Methodology tab."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]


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
