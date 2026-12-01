"""What's New: a recurring digest of recent changes.

Every comparison is lag-fair: the recent window (the last N days of
completed wells) is compared with the same N days a year earlier, counting
only reports that had been filed by the same point a year ago.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from common import (
    label_counties,
    map_company_names,
    company_name_mapping,
    short_date,
)
from wording import plural

ROOT = Path(__file__).resolve().parents[2]
LINKS = ROOT / "data/processed/map/business/report_business_links.csv"
CONTEXT = ROOT / "data/processed/water_context/well_context.csv"
WELLS = ROOT / "data/processed/groundwater/well_subsurface.csv"
WINDOW_DAYS = 90
HOTSPOT_CELL = 0.1  # degrees, ~7 miles


@st.cache_data(show_spinner="Building this month's changes…")
def load_feed_rows(exclude_location_error=True):
    rows = pd.read_csv(
        LINKS,
        usecols=["report_id", "grid_latitude", "grid_longitude", "county",
                 "proposed_use", "company_name", "drilling_end_date",
                 "date_submitted", "location_error", "map_eligible"],
        dtype={"report_id": str, "company_name": str},
    )
    rows = rows[rows["map_eligible"].astype(str) == "True"]
    if exclude_location_error:
        rows = rows[pd.to_numeric(rows["location_error"],
                                  errors="coerce").fillna(0) == 0]
    rows["end"] = pd.to_datetime(rows.pop("drilling_end_date"),
                                 errors="coerce")
    rows["submitted"] = pd.to_datetime(rows.pop("date_submitted"),
                                       errors="coerce")
    rows["county"] = label_counties(rows["county"])
    mapping, _ = company_name_mapping(True)
    rows["company_name"] = map_company_names(
        rows["company_name"].fillna("Unknown company"), mapping)
    if CONTEXT.exists():
        context = pd.read_csv(CONTEXT, dtype={"report_id": str})
        served = ("in_public_water_system"
                  if "in_public_water_system" in context else "in_water_ccn")
        rows = rows.merge(
            context[["report_id", served]].rename(columns={served:
                                                           "served"}),
            on="report_id", how="left")
        rows["served"] = rows["served"].astype(str).eq("True")
    wells = pd.read_csv(WELLS, usecols=["report_id", "plugged_within_48h",
                                        "water_supply_use"],
                        dtype={"report_id": str})
    rows = rows.merge(wells, on="report_id", how="left")
    for col in ["plugged_within_48h", "water_supply_use"]:
        rows[col] = rows[col].astype(str).eq("True")
    return rows


def windows(rows, snap, days=WINDOW_DAYS):
    start = snap - pd.Timedelta(days=days)
    then = snap - pd.DateOffset(years=1)
    then_start = then - pd.Timedelta(days=days)
    recent = rows[(rows["end"] > start) & (rows["end"] <= snap)]
    prior = rows[(rows["end"] > then_start) & (rows["end"] <= then)
                 & (rows["submitted"] <= then)]
    return recent, prior, (start, snap), (then_start, then)


def _pct(now, then):
    return f"{(now - then) / then:+.0%}" if then else "new"


def _open_site_from_hotspot():
    event = st.session_state.get("feed_hotspots")
    cells = st.session_state.get("_feed_hotspot_cells")
    try:
        row = event["selection"]["rows"][0]
    except (KeyError, IndexError, TypeError):
        return
    if cells is None or row >= len(cells):
        return
    lat, lon = cells[row]
    for key, value in (("gw_lat", round(lat, 4)), ("gw_lon", round(lon, 4))):
        st.session_state[key] = value
        st.session_state[f"_kept_{key}"] = value
    st.session_state["gw_site_label"] = (round(lat, 4), round(lon, 4),
                                         "hotspot from What's New")
    st.session_state["gw_site_mode"] = "tract"
    st.session_state["nav_page"] = "Land check"


def render(snapshot, momentum, exclude_location_error):
    rows = load_feed_rows(exclude_location_error)
    recent, prior, (r0, r1), (p0, p1) = windows(rows, snapshot)
    st.markdown("### What's new")
    st.write(
        f"Wells completed **{short_date(r0)}–{short_date(r1)}, "
        f"{r1.year}** compared with the same dates a year earlier "
        f"({short_date(p0)}–{short_date(p1)}, {p1.year}), counting only "
        f"reports that had been filed by {short_date(p1)}, {p1.year}, so "
        "both sides carry the same filing delay. Data current through "
        f"{short_date(snapshot)}, {snapshot.year}."
    )

    # Statewide pulse
    def count(frame, mask=None):
        return int(mask.sum()) if mask is not None else len(frame)
    pulse = [
        ("All reports", count(recent), count(prior)),
        ("Domestic wells", count(recent, recent["proposed_use"] ==
                                 "Domestic"),
         count(prior, prior["proposed_use"] == "Domestic")),
        ("Self-supplied homes",
         count(recent, (recent["proposed_use"] == "Domestic")
               & ~recent["served"]),
         count(prior, (prior["proposed_use"] == "Domestic")
               & ~prior["served"])),
        ("Dry holes", count(recent, recent["water_supply_use"]
                            & recent["plugged_within_48h"]),
         count(prior, prior["water_supply_use"]
               & prior["plugged_within_48h"])),
    ]
    cols = st.columns(len(pulse))
    for col, (label, now, then) in zip(cols, pulse):
        col.metric(label, f"{now:,}", delta=_pct(now, then),
                   delta_color="inverse" if label == "Dry holes"
                   else "normal",
                   help=f"Same window a year earlier: {then:,}.")

    # Hotspots
    st.subheader("Growth hotspots beyond the pipes")
    dom = lambda d: d[(d["proposed_use"] == "Domestic")  # noqa: E731
                      & ~d["served"]].assign(
        cell_lat=lambda x: ((np.floor(x["grid_latitude"] / HOTSPOT_CELL)
                             + 0.5) * HOTSPOT_CELL).round(3),
        cell_lon=lambda x: ((np.floor(x["grid_longitude"] / HOTSPOT_CELL)
                             + 0.5) * HOTSPOT_CELL).round(3))
    now_cells = dom(recent).groupby(["cell_lat", "cell_lon"]).agg(
        now=("report_id", "size"),
        county=("county", lambda s: s.value_counts().index[0]))
    then_cells = dom(prior).groupby(["cell_lat", "cell_lon"]).size().rename(
        "then")
    cells = now_cells.join(then_cells, how="left").fillna({"then": 0})
    cells["change"] = cells["now"] - cells["then"]
    cells = cells[cells["now"] >= 5].nlargest(10, "change").reset_index()
    if cells.empty:
        st.caption("No area added at least 5 self-supplied homes in this "
                   "window.")
    else:
        st.session_state["_feed_hotspot_cells"] = list(
            zip(cells["cell_lat"], cells["cell_lon"]))
        st.dataframe(
            cells[["county", "now", "then", "change", "cell_lat",
                   "cell_lon"]],
            hide_index=True, width="stretch", key="feed_hotspots",
            on_select=_open_site_from_hotspot, selection_mode="single-row",
            column_config={
                "county": "County",
                "now": st.column_config.NumberColumn("New domestic wells",
                                                     format="%d"),
                "then": st.column_config.NumberColumn("A year earlier",
                                                      format="%d"),
                "change": st.column_config.NumberColumn("Change",
                                                        format="%+d"),
                "cell_lat": st.column_config.NumberColumn("Lat",
                                                          format="%.2f"),
                "cell_lon": st.column_config.NumberColumn("Lon",
                                                          format="%.2f"),
            },
        )
        st.caption("About 7-mile areas outside every public water system. "
                   "Select a row to open Land check there.")

    # Market movers
    st.subheader("Market movers (last 12 months)")
    movers = momentum[(momentum["last_12m"] >= 20)
                      | (momentum["prior_12m"] >= 20)]
    up_col, down_col = st.columns(2)
    for col, frame, title in [
        (up_col, movers.nlargest(5, "change"), "Growing"),
        (down_col, movers.nsmallest(5, "change"), "Pulling back"),
    ]:
        with col:
            st.markdown(f"**{title}**")
            for name, row in frame.iterrows():
                st.markdown(f"- {name}: {plural(int(row['last_12m']), 'report')} "
                            f"({int(row['change']):+,} vs prior 12 months)")

    # Dry-hole alerts
    st.subheader("Dry-hole alerts")
    year_ago = snapshot - pd.DateOffset(years=1)
    supply = rows[rows["water_supply_use"]]
    last12 = supply[(supply["end"] > year_ago) & (supply["end"] <= snapshot)]
    history = supply[supply["end"].dt.year.between(2011, 2020)]
    recent_rate = last12.groupby("county").agg(
        wells=("report_id", "size"), dry=("plugged_within_48h", "sum"))
    base_rate = history.groupby("county")["plugged_within_48h"].mean()
    recent_rate["rate"] = recent_rate["dry"] / recent_rate["wells"]
    recent_rate["usual"] = base_rate
    alerts = recent_rate[(recent_rate["wells"] >= 20)
                         & (recent_rate["dry"] >= 3)
                         & (recent_rate["rate"] >= 2 * recent_rate["usual"])]
    if alerts.empty:
        st.caption("No county's dry-hole rate in the last 12 months is at "
                   "least double its 2011–2020 rate (counties with 20+ "
                   "water wells and 3+ dry holes).")
    else:
        dry_last12 = last12[last12["plugged_within_48h"]]
        for county, row in alerts.sort_values("rate",
                                              ascending=False).iterrows():
            by_company = dry_last12[dry_last12["county"] == county][
                "company_name"].value_counts()
            line = (f"- **{county}**: {row['rate']:.1%} of "
                    f"{int(row['wells'])} water wells were plugged within 48 "
                    f"hours, vs {row['usual']:.1%} in 2011–2020.")
            if len(by_company) and by_company.iloc[0] / by_company.sum() >= 0.7:
                line += (f" ⚠️ {by_company.iloc[0]} of {by_company.sum()} "
                         f"came from one company ({by_company.index[0]}), "
                         "so this may reflect one driller's practice, such "
                         "as plugging test holes, more than ground "
                         "conditions.")
            st.markdown(line)
        st.caption("Last 12 months of completions; recent dry holes may "
                   "still be under-reported. Alerts dominated by one "
                   "company are flagged.")

    # County surges
    st.subheader("Biggest county changes")
    now_c = recent.groupby("county").size()
    then_c = prior.groupby("county").size()
    surge = pd.DataFrame({"now": now_c, "then": then_c}).fillna(0)
    surge = surge[surge["then"] >= 20]
    surge["pct"] = surge["now"] / surge["then"] - 1
    up, down = surge.nlargest(5, "pct"), surge.nsmallest(5, "pct")
    up_col, down_col = st.columns(2)
    for col, frame, title in [(up_col, up, "Up"), (down_col, down, "Down")]:
        with col:
            st.markdown(f"**{title}**")
            for county, row in frame.iterrows():
                st.markdown(f"- {county}: {plural(int(row['now']), 'report')} "
                            f"({row['pct']:+.0%})")
    st.caption("All report types; counties with at least 20 reports in the "
               "earlier window.")
