
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import sys

# Page modules live next to this file; shared pure packages (costs,
# matching, wording) live in src/.
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import groundwater_page  # noqa: E402
import land_check  # noqa: E402
import methodology_page  # noqa: E402
from costs.config import (assumptions_table, checks_table,  # noqa: E402
                          public_method_text, public_sources_text)
import batch_page  # noqa: E402
import consent  # noqa: E402
import features  # noqa: E402
import water_context  # noqa: E402
import whats_new  # noqa: E402
from matching.names import display_case  # noqa: E402
from common import (  # noqa: E402
    CORE_START_YEAR,
    FIRST_YEAR,
    MIN_REPORTS_PER_YEAR,
    NEUTRAL,
    SERIES_COLORS,
    USE_GROUP_COLORS,
    annual_bar_chart,
    company_change_breakdown,
    company_momentum,
    company_name_mapping,
    county_label,
    data_snapshot,
    drop_invalid_state,
    keep_widget_state,
    label_counties,
    license_moves,
    load_entity_summary,
    load_tdlr_licenses,
    load_report_dates,
    map_company_names,
    render_period_change,
    scroll_to_top_on_page_change,
    seed_state_from_url,
    show_chart,
    sync_url,
    tdlr_status,
    texas_map_layout,
    basemap,
    use_filter,
    use_group,
)


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]

MAP_PATH = ROOT / "data/processed/map/spatial_activity_grid.csv"
BUSINESS_PATH = ROOT / "data/processed/map/business"
CENSUS_MAP_PATH = ROOT / "data/processed/map"
COMPANY_NAMES_PATH = (
    ROOT
    / "data/processed/company_entity_resolution/company_display_names.csv"
)
REPORT_LINKS_PATH = BUSINESS_PATH / "report_business_links.csv"

import data_version  # noqa: E402

data_version.clear_caches_if_changed(st)

st.set_page_config(
    page_title="Texas Land Check",
    page_icon="🗺️",
    layout="wide",
    initial_sidebar_state="auto",
)


# ---------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------

@st.cache_data
def load_statewide_data():
    if not MAP_PATH.exists():
        raise FileNotFoundError(f"Processed statewide data not found: {MAP_PATH}")

    df = pd.read_csv(MAP_PATH)
    if "location_error_1_reports" not in df.columns:
        raise ValueError(
            "The statewide data is missing location_error_1_reports. "
            "Rebuild it with src/visualization/build_spatial_activity.py."
        )

    for col in [
        "year",
        "report_count",
        "latitude",
        "longitude",
        "location_error_1_reports",
    ]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df["location_error_1_reports"].isna().any():
        raise ValueError("Invalid source location-error counts in statewide data.")
    if (
        (df["location_error_1_reports"] < 0).any()
        or (
            df["location_error_1_reports"] > df["report_count"]
        ).any()
    ):
        raise ValueError(
            "Source location-error counts must be between zero and "
            "report_count."
        )

    df["county"] = label_counties(df["county"])
    df["proposed_use"] = df["proposed_use"].fillna("Unknown")

    df = df.dropna(
        subset=["latitude", "longitude", "year", "report_count"]
    )
    # Years before FIRST_YEAR hold a few hundred stray reports in total.
    return df[df["year"] >= FIRST_YEAR]


@st.cache_data
def load_county_land_area():
    path = CENSUS_MAP_PATH / "texas_county_land_area.csv"
    if not path.exists():
        raise FileNotFoundError(
            f"County land-area data not found: {path}. "
            "Run src/visualization/build_census_comparison_data.py."
        )

    data = pd.read_csv(path)
    data["land_area_sq_mi"] = pd.to_numeric(
        data["land_area_sq_mi"],
        errors="coerce",
    )
    data["county"] = data["county"].map(county_label)
    if data["land_area_sq_mi"].isna().any() or (
        data["land_area_sq_mi"] <= 0
    ).any():
        raise ValueError("County land-area data contains invalid values.")
    return data


@st.cache_data
def load_building_permits():
    path = CENSUS_MAP_PATH / "texas_county_building_permits.csv"
    if not path.exists():
        raise FileNotFoundError(
            f"County permits data not found: {path}. "
            "Run src/visualization/build_census_comparison_data.py."
        )

    data = pd.read_csv(path)
    for column in ["year", "permitted_housing_units"]:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    if data[["year", "permitted_housing_units"]].isna().any().any():
        raise ValueError("County permits data contains invalid values.")
    data["county"] = data["county"].map(county_label)
    data["year"] = data["year"].astype(int)
    data["permitted_housing_units"] = data[
        "permitted_housing_units"
    ].astype(int)
    if data.duplicated(["county", "year"]).any():
        raise ValueError("County permits data contains duplicate county-years.")
    return data


def reporting_lag_summary(rows):
    """Filing lag over the same map-eligible reports the app counts."""
    lag_days = (rows["submitted"] - rows["end"]).dt.days
    nonnegative_lags = lag_days[lag_days >= 0]
    return {
        "total_rows": len(lag_days),
        "valid_pairs": int(lag_days.notna().sum()),
        "missing_date_pairs": int(lag_days.isna().sum()),
        "negative_lags": int((lag_days < 0).sum()),
        "median_days": (
            float(nonnegative_lags.median())
            if not nonnegative_lags.empty else None
        ),
        "p90_days": (
            float(nonnegative_lags.quantile(0.9))
            if not nonnegative_lags.empty else None
        ),
    }


@st.cache_data(show_spinner="Loading company data…")
def load_company_data(combine_variants=True, exclude_location_error=True):
    """Company, county-year and driller aggregates, built from report-level
    links so the same location-error filter applies as everywhere else."""
    if not REPORT_LINKS_PATH.exists():
        raise FileNotFoundError(
            f"Processed company data not found: {REPORT_LINKS_PATH}"
        )
    links = pd.read_csv(
        REPORT_LINKS_PATH,
        usecols=["report_id", "grid_latitude", "grid_longitude", "county",
                 "year", "proposed_use", "company_name", "driller_name",
                 "license_number", "location_error", "map_eligible"],
        dtype={"report_id": str, "license_number": str,
               "company_name": str, "driller_name": str},
    )
    links = links[links["map_eligible"].astype(str) == "True"]
    if exclude_location_error:
        links = links[pd.to_numeric(links["location_error"],
                                    errors="coerce").fillna(0) == 0]
    links["year"] = pd.to_numeric(links["year"], errors="coerce")
    links = links.dropna(subset=["year"])
    links["year"] = links["year"].astype(int)
    links = links[links["year"] >= FIRST_YEAR]

    name_map, _ = company_name_mapping(combine_variants)
    links["company_name"] = map_company_names(
        links["company_name"].fillna("Unknown company"), name_map
    )
    links["county"] = label_counties(links["county"])
    links["proposed_use"] = links["proposed_use"].fillna("Unknown")
    links["driller_name"] = links["driller_name"].fillna("Unknown driller")
    links["license_number"] = links["license_number"].fillna("Unknown")
    links = links.rename(columns={"grid_latitude": "latitude",
                                  "grid_longitude": "longitude"})

    spatial = (
        links.groupby(["latitude", "longitude", "county", "year",
                       "proposed_use", "company_name"], as_index=False)
        ["report_id"].nunique().rename(columns={"report_id":
                                                "distinct_reports"})
    )
    county_year = (
        links.groupby(["county", "year", "company_name"], as_index=False)
        ["report_id"].nunique().rename(columns={"report_id":
                                                "distinct_reports"})
    )
    drillers = (
        links.groupby(["latitude", "longitude", "county", "year",
                       "proposed_use", "company_name", "driller_name",
                       "license_number"], as_index=False)
        ["report_id"].nunique().rename(columns={"report_id":
                                                "distinct_reports"})
    )
    return spatial, county_year, drillers


def render_csv_download(data, file_name, label="Download filtered data (CSV)"):
    if not data.empty:
        st.download_button(
            label,
            data=data.to_csv(index=False).encode("utf-8"),
            file_name=file_name,
            mime="text/csv",
            width="stretch",
        )


def render_county_standouts(filtered, year_range, latest_year):
    """Rank counties by intensity or growth instead of raw size."""
    measure = st.radio(
        "Rank counties by",
        ["Reports per square mile", "Growth", "Total reports"],
        horizontal=True, key="standout_measure",
        help="Totals mostly track county size; per-square-mile and growth "
             "show which places are actually unusual.",
    )
    totals = filtered.groupby("county")["report_count"].sum()
    if measure == "Reports per square mile":
        try:
            land = load_county_land_area().set_index("county")
        except (FileNotFoundError, ValueError) as exc:
            st.warning(str(exc))
            return
        table = pd.DataFrame({"reports": totals}).join(land, how="inner")
        table = table[table["reports"] >= 25]
        table["value"] = table["reports"] / table["land_area_sq_mi"]
        label, fmt = "Reports per square mile", ":.2f"
        note = ("Land area: Census 2020 County Gazetteer. Counties with at "
                "least 25 selected reports.")
    elif measure == "Growth":
        last = min(year_range[1], latest_year - 1)
        recent = (last - 2, last)
        prior = (last - 5, last - 3)
        by_year = filtered.groupby(["county", "year"])["report_count"].sum()
        by_year = by_year.reset_index()
        rec = by_year[by_year["year"].between(*recent)].groupby(
            "county")["report_count"].sum()
        pri = by_year[by_year["year"].between(*prior)].groupby(
            "county")["report_count"].sum()
        table = pd.DataFrame({"reports": rec, "prior": pri}).fillna(0)
        table = table[table["prior"] >= 30]
        table["value"] = table["reports"] / table["prior"] - 1
        label, fmt = (f"Change, {recent[0]}–{recent[1]} vs "
                      f"{prior[0]}–{prior[1]}"), ":+.0%"
        note = ("Complete years only; counties with at least 30 reports in "
                "the earlier period.")
    else:
        table = pd.DataFrame({"reports": totals})
        table["value"] = table["reports"]
        label, fmt = "Submitted reports", ":,"
        note = "Raw totals mostly reflect county size and population."
    table = table.nlargest(15, "value").reset_index()
    if table.empty:
        st.info("No counties meet the threshold for these filters.")
        return
    fig = px.bar(table.sort_values("value"), x="value", y="county",
                 orientation="h",
                 color_discrete_sequence=[SERIES_COLORS[0]],
                 hover_data={"reports": ":,", "value": fmt},
                 labels={"value": label, "county": "",
                         "reports": "Reports"})
    if measure == "Growth":
        fig.update_xaxes(tickformat="+.0%")
    fig.update_layout(height=480)
    show_chart(fig)
    st.caption(note)


@st.cache_data(show_spinner="Building the county comparison…")
def county_comparison_table(county_year, latest_year):
    """One row per county with the app's key indicators."""
    last = latest_year - 1
    rows = pd.DataFrame(index=sorted(county_year["county"].unique()))
    rows.index.name = "County"

    totals = county_year[county_year["year"].between(last - 4, last)]
    rows["Reports, last 5 yrs"] = totals.groupby("county")[
        "distinct_reports"].sum()

    recent3 = county_year[county_year["year"].between(last - 2, last)]
    shares = recent3.groupby(["county", "company_name"])[
        "distinct_reports"].sum()
    shares = shares / shares.groupby(level="county").transform("sum")
    by_county = shares.groupby(level="county")
    rows["Top-5 share"] = by_county.apply(
        lambda v: v.sort_values(ascending=False).head(5).sum())
    rows["HHI"] = by_county.apply(lambda v: float((v * 100).pow(2).sum()))
    small = recent3.groupby("county")["distinct_reports"].sum() < 30
    rows.loc[rows.index.isin(small[small].index), ["Top-5 share", "HHI"]] = None

    if water_context.available():
        growth = water_context.load_domestic_growth()
        served = ("in_public_water_system" if "in_public_water_system"
                  in growth else "in_water_ccn")
        outside = growth[~growth[served]]
        rec = outside[outside["year"].between(last - 4, last)].groupby(
            "county")["domestic_wells"].sum()
        pri = outside[outside["year"].between(last - 14, last - 10)].groupby(
            "county")["domestic_wells"].sum()
        rows["Self-supplied homes, last 5 yrs"] = rec
        rows["Change vs 10 yrs earlier"] = (rec / pri.where(pri >= 20) - 1)
        rows["Monitored water level change (ft)"] = (
            water_context.county_monitored_change()
            .set_index("county")["monitored_change_ft"])
        drought = water_context.load_drought_drilling()
        if not drought.empty:
            d = drought[drought["year"].between(last - 9, last)].groupby(
                "county")[["dry_holes", "supply_wells"]].sum()
            rows["Dry-hole rate, 10 yrs"] = (
                d["dry_holes"] / d["supply_wells"].where(
                    d["supply_wells"] >= 50))
        jobs, _ = water_context.load_frac()
        if not jobs.empty:
            rows["Frac water, last 5 yrs (acre-ft)"] = (
                jobs[jobs["year"].between(last - 4, last)]
                .groupby("county")["water_gal"].sum()
                / water_context.ACRE_FOOT_GAL)
    return rows.reset_index(), (last - 4, last)


def _open_county_from_table():
    event = st.session_state.get("county_compare_table")
    table = st.session_state.get("_county_compare_rows")
    try:
        row = event["selection"]["rows"][0]
    except (KeyError, IndexError, TypeError):
        return
    if table is not None and row < len(table):
        st.session_state["county_selection"] = table[row]


def render_county_comparison(county_year):
    table, years = county_comparison_table(county_year, latest_year)
    with st.expander(f"Compare all {len(table)} counties", expanded=False):
        st.caption(
            "Sort by any column; select a row to open that county below. "
            f"Last 5 complete years = {years[0]}–{years[1]}. Self-supplied "
            "homes are new domestic wells outside every public water system. "
            "Blank cells have too little data."
        )
        st.session_state["_county_compare_rows"] = table["County"].tolist()
        st.dataframe(
            table, hide_index=True, width="stretch", height=420,
            key="county_compare_table", on_select=_open_county_from_table,
            selection_mode="single-row",
            column_config={
                "Reports, last 5 yrs": st.column_config.NumberColumn(
                    format="%d"),
                "Self-supplied homes, last 5 yrs":
                    st.column_config.NumberColumn(format="%d"),
                "Change vs 10 yrs earlier": st.column_config.NumberColumn(
                    format="percent"),
                "Dry-hole rate, 10 yrs": st.column_config.NumberColumn(
                    format="percent"),
                "Monitored water level change (ft)":
                    st.column_config.NumberColumn(
                        format="%+.0f",
                        help="Same TWDB-monitored wells, 2001–2010 vs "
                             "2017–2026 mean depth to water. Positive = "
                             "deeper."),
                "Top-5 share": st.column_config.NumberColumn(
                    format="percent"),
                "HHI": st.column_config.NumberColumn(format="%.0f"),
                "Frac water, last 5 yrs (acre-ft)":
                    st.column_config.NumberColumn(format="%,.0f"),
            },
        )


def top_category_summary(data, category_column, value_column):
    totals = data.groupby(category_column)[value_column].sum()
    if totals.empty or totals.sum() <= 0:
        return None

    top_value = totals.idxmax()
    total_value = totals.sum()
    return (
        str(top_value),
        int(totals.loc[top_value]),
        float(totals.loc[top_value] / total_value * 100),
    )



try:
    df = load_statewide_data()
except (FileNotFoundError, ValueError) as exc:
    st.error(str(exc))
    st.stop()


# ---------------------------------------------------------
# NAVIGATION
# ---------------------------------------------------------

# Buyer tools lead: they answer the core user's question ("what am I
# buying?"). Market-data pages serve drillers and suppliers, a different
# audience, so they sit in a collapsed section (or are hidden by a flag).
BUYER_PAGES = ["Land check", "Batch & compare", "Water-level trends",
               "Terms & sources"]
BUYER_CAPTIONS = ["Check a tract before you buy",
                  "Many tracts at once, side by side",
                  "Where groundwater is dropping",
                  "Terms, sources and methodology"]
MARKET_PAGES = ["What's New", "Statewide Activity", "Company Explorer",
                "County Intelligence"]
MARKET_CAPTIONS = ["Latest well filings", "Drilling across Texas",
                   "Drilling companies", "One county"]
if not features.flag("SHOW_MARKET_DATA"):
    MARKET_PAGES, MARKET_CAPTIONS = [], []
PAGES = BUYER_PAGES + MARKET_PAGES

seed_state_from_url()
keep_widget_state()
if st.session_state.get("nav_page") == "Groundwater Site Check":
    st.session_state["nav_page"] = "Land check"  # old links
drop_invalid_state("nav_page", PAGES)
st.session_state.setdefault("nav_page", "Land check")
page = st.session_state["nav_page"]


def _nav_from(key):
    if st.session_state.get(key):
        st.session_state["nav_page"] = st.session_state[key]


# Each radio shows the current page only if it's one of its own.
st.session_state["nav_buyer"] = page if page in BUYER_PAGES else None
st.session_state["nav_market"] = page if page in MARKET_PAGES else None

st.sidebar.title("Texas Land Check")
st.sidebar.radio("Buyer tools", BUYER_PAGES, key="nav_buyer",
                 captions=BUYER_CAPTIONS,
                 on_change=_nav_from, args=("nav_buyer",))
if MARKET_PAGES:
    with st.sidebar.expander("Market data (drillers & suppliers)",
                             expanded=page in MARKET_PAGES):
        st.radio("Market data", MARKET_PAGES, key="nav_market",
                 captions=MARKET_CAPTIONS,
                 label_visibility="collapsed",
                 on_change=_nav_from, args=("nav_market",))
st.sidebar.caption(
    "Screening estimates from public records, not engineering, geoscience, "
    "legal or survey work. See Terms & sources for the full notice.")
scroll_to_top_on_page_change(page)

# Optional click-through (off by default): Land check and Batch wait for an
# acknowledgment; Terms & sources and the other pages stay open.
if features.flag("REQUIRE_CONSENT"):
    consent.render_gate(page)

combine_names = True
if page in ("Company Explorer", "County Intelligence"):
    combine_names = st.sidebar.checkbox(
        "Resolve company names",
        value=True,
        key="combine_names",
        help="Groups reported name variants into one company using "
             "evidence: identical names apart from case, punctuation or "
             "legal suffix; the same Texas taxpayer number; or a "
             "near-identical spelling filed by the same licensed driller in "
             "the same years. Spelling similarity alone never merges names.",
    )

# One location-quality setting for every page, so the same question gives
# the same numbers wherever it is asked.
# Analyst settings stay out of a buyer's way: one collapsed section.
advanced = st.sidebar.expander("Advanced")
exclude_location_error = advanced.checkbox(
    "Exclude location-flagged reports",
    value=True,
    key="exclude_location_error",
    help="Leaves out reports TWDB marks with LocationError=1 (about 0.3%). "
         "Applies on every page. The flag is shown as recorded and is not "
         "independently verified.",
)

try:
    report_rows = load_report_dates(combine_names)
except FileNotFoundError as exc:
    st.error(str(exc))
    st.stop()
snapshot = data_snapshot(report_rows)
if exclude_location_error:
    report_rows = report_rows[report_rows["location_error"] == 0]
latest_year = snapshot.year
pre_core_reports = int(
    (report_rows["year"] < FIRST_YEAR).sum()
)

DATA_NOTE = (
    "Core data: TWDB Submitted Drillers Reports, filed from February 2001 "
    f"and current through {snapshot:%b} {snapshot.day}, {snapshot.year}. "
    "Years are completion years, so wells finished in 2000 and filed from "
    "February 2001 appear as 2000. Pages default to "
    f"{CORE_START_YEAR}–{latest_year}; {pre_core_reports:,} reports with "
    f"completion dates before {FIRST_YEAR} are excluded."
)
if page in MARKET_PAGES:
    st.caption(DATA_NOTE)


# =========================================================
# PAGE 1: STATEWIDE ACTIVITY
# =========================================================

if page == "Statewide Activity":

    st.markdown("### Statewide · Growth beyond the pipes")

    if water_context.available():
        water_context.render_growth_outside_utilities(latest_year)
        water_context.render_parcel_profile()
        st.divider()

    st.markdown("### Drilling activity")
    st.caption(
        "Everything below uses the sidebar filters. Report locations are "
        "reported drilling activity, not necessarily active wells."
    )

    st.sidebar.header("Activity filters")

    max_year = int(df["year"].max())

    year_range = st.sidebar.slider(
        "Completion year",
        min_value=FIRST_YEAR,
        max_value=max_year,
        value=(CORE_START_YEAR, max_year),
        key="statewide_year",
    )

    selected_uses = use_filter(df["proposed_use"].unique(), "statewide_uses")

    selected_counties = st.sidebar.multiselect(
        "County",
        options=sorted(df["county"].unique()),
        placeholder="All counties",
        help="Leave empty to include all counties.",
        key="statewide_counties",
    )


    county_filter = (
        df["county"].isin(selected_counties)
        if selected_counties
        else True
    )

    matched_reports = df[
        (df["year"] >= year_range[0])
        & (df["year"] <= year_range[1])
        & (df["proposed_use"].isin(selected_uses))
        & county_filter
    ].copy()
    filtered = matched_reports.copy()
    if exclude_location_error:
        filtered["report_count"] -= filtered["location_error_1_reports"]
        filtered["location_error_1_reports"] = 0
        filtered = filtered[filtered["report_count"] > 0].copy()

    # Report-level rows with the same filters, for partial-year comparisons.
    rows_filtered = report_rows[
        report_rows["proposed_use"].isin(selected_uses)
        & (
            report_rows["county"].isin(selected_counties)
            if selected_counties else True
        )
        & (
            report_rows["location_error"] == 0
            if exclude_location_error else True
        )
    ]

    map_data = (
        filtered
        .groupby(["latitude", "longitude"], as_index=False)
        .agg(
            report_count=("report_count", "sum"),
            counties=("county", lambda x: ", ".join(sorted(set(x)))),
        )
    )

    annual = (
        filtered.groupby("year", as_index=False)["report_count"]
        .sum()
    )

    total_reports = int(filtered["report_count"].sum())
    matched_report_count = int(matched_reports["report_count"].sum())
    flagged_report_count = int(
        matched_reports["location_error_1_reports"].sum()
    )

    c1, c2, c3, c4 = st.columns(4)

    c1.metric(
        "Reports",
        f"{total_reports:,}",
        help="Submitted reports matching the selected years, uses, and "
             f"counties ({year_range[0]}–{year_range[1]}).",
    )
    c2.metric(
        "Map cells",
        f"{len(map_data):,}",
        help="Distinct approximate map locations after grouping the matching reports.",
    )
    c3.metric(
        "Counties",
        f"{filtered['county'].nunique():,}",
        help="Counties represented by the matching reports.",
    )
    years_shown = year_range[1] - year_range[0] + 1
    c4.metric(
        "Reports per year",
        f"{total_reports / years_shown:,.0f}",
        help=f"Average over {years_shown} selected years. The current "
             "year is partial, so this is a lower bound when it is included.",
    )

    render_csv_download(
        filtered,
        "texas_drilling_activity_filtered.csv",
    )


    st.divider()
    st.subheader("Where is drilling activity happening?")

    if not map_data.empty:

        fig = px.scatter_map(
            map_data,
            lat="latitude",
            lon="longitude",
            size="report_count",
            color="report_count",
            color_continuous_scale="Viridis",
            size_max=15,
            hover_data={
                "report_count": ":,",
                "counties": True,
                "latitude": False,
                "longitude": False,
            },
            labels={
                "report_count": "Submitted reports",
                "counties": "County",
            },
        )
        texas_map_layout(fig)
        fig.update_layout(coloraxis_colorbar_title="Reports")

        show_chart(fig)
        st.caption(
            "Coordinates are snapped to 0.05° grid-cell centers. Overlapping "
            "markers represent reports assigned to the same approximate cell, "
            "not verified identical well locations. Use the map's buttons or "
            "double-click to zoom; scrolling moves the page."
        )

    else:
        st.warning("No activity matches these filters.")

    st.divider()
    st.subheader("How has activity changed over time?")

    if not annual.empty:
        status = render_period_change(
            rows_filtered[rows_filtered["year"].between(*year_range)],
            annual, "report_count", "Statewide activity", snapshot,
            year_range,
        )
        annual_bar_chart(annual, "report_count", snapshot, status)

        mix_activity = df[
            (df["year"] >= year_range[0])
            & (df["year"] <= year_range[1])
            & county_filter
        ].copy()
        if exclude_location_error:
            mix_activity["report_count"] -= (
                mix_activity["location_error_1_reports"]
            )
            mix_activity = mix_activity[
                mix_activity["report_count"] > 0
            ].copy()
        mix_activity["use_group"] = mix_activity["proposed_use"].map(
            use_group
        )

        use_mix_by_year = (
            mix_activity.groupby(
                ["year", "use_group"],
                as_index=False,
            )["report_count"]
            .sum()
        )
        year_totals = use_mix_by_year.groupby("year")["report_count"].sum()
        sparse_years = year_totals[year_totals < MIN_REPORTS_PER_YEAR].index
        use_mix_by_year = use_mix_by_year[
            ~use_mix_by_year["year"].isin(sparse_years)
        ]
        if not use_mix_by_year.empty:
            use_mix_by_year["share_percent"] = (
                use_mix_by_year["report_count"]
                / use_mix_by_year.groupby("year")["report_count"]
                .transform("sum")
                * 100
            )
            st.subheader("How the proposed-use mix is shifting")
            mix_fig = px.area(
                use_mix_by_year,
                x="year",
                y="share_percent",
                color="use_group",
                category_orders={"use_group": list(USE_GROUP_COLORS)},
                color_discrete_map=USE_GROUP_COLORS,
                custom_data=["report_count"],
                labels={
                    "year": "Completion year",
                    "share_percent": "Share of reports",
                    "use_group": "Use group",
                },
            )
            mix_fig.update_traces(
                hovertemplate="%{x} · %{fullData.name}: %{y:.1f}% "
                              "(%{customdata[0]:,} reports)<extra></extra>",
                line_width=1,
            )
            mix_fig.update_layout(
                height=380, hovermode="x unified",
                legend=dict(orientation="h", y=1.12, x=0, title=None),
            )
            mix_fig.update_yaxes(range=[0, 100], ticksuffix="%")
            mix_fig.update_xaxes(tickformat="d")
            show_chart(mix_fig)
            hidden_note = (
                f" Years with fewer than {MIN_REPORTS_PER_YEAR} reports are "
                f"hidden ({len(sparse_years)} here)."
                if len(sparse_years) else ""
            )
            st.caption(
                "Shares by use group; the proposed-use filter is ignored here "
                "so each year shows the full mix. Selected years, counties, "
                "and location-flag exclusion still apply. The current year is "
                "partial." + hidden_note
            )

    st.divider()
    st.subheader("Which counties stand out?")
    render_county_standouts(filtered, year_range, latest_year)

    st.subheader("Which counties are unusually specialized?")
    st.caption(
        "Location quotient compares a proposed use's share within a county "
        "with its statewide share for the same years. Values above 1 indicate "
        "over-representation, not a high absolute report count."
    )

    LQ_MIN_REPORTS = 100
    period_data = df[
        (df["year"] >= year_range[0])
        & (df["year"] <= year_range[1])
    ].copy()
    if exclude_location_error:
        period_data["report_count"] -= period_data["location_error_1_reports"]
        period_data = period_data[period_data["report_count"] > 0].copy()

    state_total = int(period_data["report_count"].sum())
    county_totals = (
        period_data.groupby("county")["report_count"]
        .sum()
        .rename("county_total")
    )
    state_use_totals = (
        period_data.groupby("proposed_use")["report_count"]
        .sum()
        .rename("state_use_total")
    )
    county_use_totals = (
        filtered.groupby(["county", "proposed_use"], as_index=False)
        ["report_count"]
        .sum()
    )

    distinctiveness = pd.DataFrame()
    if state_total and not county_use_totals.empty:
        distinctiveness = county_use_totals.join(
            county_totals,
            on="county",
        ).join(
            state_use_totals,
            on="proposed_use",
        )
        # "Unknown" use and county mostly measure data quality, not
        # specialization.
        distinctiveness = distinctiveness[
            (distinctiveness["report_count"] >= LQ_MIN_REPORTS)
            & (distinctiveness["county_total"] > 0)
            & (distinctiveness["state_use_total"] > 0)
            & (distinctiveness["proposed_use"] != "Unknown")
            & (distinctiveness["county"] != "Unknown")
        ].copy()

        if not distinctiveness.empty:
            distinctiveness["location_quotient"] = (
                distinctiveness["report_count"]
                / distinctiveness["county_total"]
            ) / (distinctiveness["state_use_total"] / state_total)
            distinctiveness["county_use"] = (
                distinctiveness["county"]
                + " · "
                + distinctiveness["proposed_use"]
            )
            top_lq = distinctiveness.sort_values(
                "location_quotient",
                ascending=False,
            ).head(15)

            standout = top_lq.iloc[0]
            st.info(
                f"Distinctive mix: {standout['county']} County's "
                f"{standout['proposed_use']} share is "
                f"{standout['location_quotient']:.1f}× the statewide share "
                f"({int(standout['report_count']):,} reports)."
            )
            fig = px.bar(
                top_lq.sort_values("location_quotient"),
                x="location_quotient",
                y="county_use",
                orientation="h",
                hover_data={
                    "report_count": ":,",
                    "county_total": ":,",
                    "location_quotient": ":.2f",
                },
                labels={
                    "location_quotient": "Location quotient",
                    "county_use": "County · proposed use",
                    "report_count": "Reports for use",
                    "county_total": "All county reports",
                },
            )
            fig.add_vline(x=1, line_dash="dash", line_color="gray")
            fig.update_layout(height=500)
            show_chart(fig)
            st.caption(
                f"Only county/use combinations with at least {LQ_MIN_REPORTS} "
                "selected reports are shown; the \"Unknown\" use and county "
                "are left out. A high quotient is a relative share, not "
                "evidence of a cause or a forecast."
            )
        else:
            st.info(
                f"No county/use combinations meet the {LQ_MIN_REPORTS}-report "
                "threshold for the current filters."
            )

    # -----------------------------------------------------
    # SPECIALIZATION OVER TIME
    # -----------------------------------------------------

    if not distinctiveness.empty:
        st.subheader("How has specialization changed over time?")
        lq_uses = (
            distinctiveness.groupby("proposed_use")["report_count"].sum()
            .sort_values(ascending=False).index.tolist()
        )
        default_use = (
            "Fracking Supply" if "Fracking Supply" in lq_uses else lq_uses[0]
        )
        trend_use = st.selectbox(
            "Proposed use",
            lq_uses,
            index=lq_uses.index(default_use),
            key="lq_trend_use",
        )
        trend_counties = (
            distinctiveness[distinctiveness["proposed_use"] == trend_use]
            .nlargest(5, "location_quotient")["county"].tolist()
        )
        yearly = period_data.assign(
            is_use=period_data["proposed_use"] == trend_use
        )
        yearly["use_reports"] = yearly["report_count"].where(
            yearly["is_use"], 0
        )
        county_share = (
            yearly[yearly["county"].isin(trend_counties)]
            .groupby(["county", "year"], as_index=False)
            [["use_reports", "report_count"]].sum()
        )
        county_share = county_share[county_share["report_count"] >= 20]
        county_share["share"] = (
            county_share["use_reports"] / county_share["report_count"]
        )
        state_share = (
            yearly.groupby("year")[["use_reports", "report_count"]].sum()
        )
        state_share = state_share[
            state_share["report_count"] >= MIN_REPORTS_PER_YEAR
        ]
        state_share["share"] = (
            state_share["use_reports"] / state_share["report_count"]
        )

        fig = px.line(
            county_share,
            x="year", y="share", color="county", markers=True,
            category_orders={"county": trend_counties},
            color_discrete_sequence=SERIES_COLORS,
            custom_data=["use_reports", "report_count"],
            labels={"year": "Completion year",
                    "share": f"{trend_use} share of county reports",
                    "county": "County"},
        )
        fig.update_traces(
            line_width=2, marker_size=7,
            hovertemplate="%{fullData.name} %{x}: %{y:.0%} "
                          "(%{customdata[0]:,} of %{customdata[1]:,})"
                          "<extra></extra>",
        )
        fig.add_scatter(
            x=state_share.index, y=state_share["share"], mode="lines",
            line=dict(color=NEUTRAL, width=2, dash="dash"),
            name="Statewide",
            hovertemplate="Statewide %{x}: %{y:.1%}<extra></extra>",
        )
        fig.update_layout(height=400, legend=dict(title=None))
        fig.update_yaxes(tickformat=".0%", rangemode="tozero")
        fig.update_xaxes(tickformat="d")
        show_chart(fig)
        st.caption(
            f"The five counties with the highest location quotient for "
            f"{trend_use} in the selected years. County-years with fewer "
            "than 20 reports are hidden. Shares follow drilling cycles. For "
            "oil & gas support uses, compare with rig counts before drawing "
            "conclusions."
        )

    if water_context.available():
        st.divider()
        water_context.render_drought_and_drilling(latest_year)
        st.divider()
        water_context.render_frac_water(df, latest_year)

    st.divider()
    st.subheader("Data quality and reporting lag")
    quality_columns = st.columns(4)
    flagged_share = (
        flagged_report_count / matched_report_count * 100
        if matched_report_count
        else 0
    )
    largest_cell_share = (
        int(map_data["report_count"].max()) / total_reports * 100
        if total_reports and not map_data.empty
        else 0
    )
    quality_columns[0].metric(
        "LocationError=1",
        f"{flagged_report_count:,}",
        help="Reports carrying the source flag among records matching the filters, before optional exclusion.",
    )
    quality_columns[1].metric(
        "Flagged share",
        f"{flagged_share:.2f}%",
    )
    quality_columns[2].metric(
        "Top cell share",
        f"{largest_cell_share:.2f}%",
        help="Share of reports in the single busiest grid cell. A "
             "concentration signal only; it may reflect activity "
             "concentration or grid snapping, not necessarily a data error.",
    )

    lag_summary = reporting_lag_summary(
        report_rows[report_rows["year"] >= FIRST_YEAR]
    )
    median_days = lag_summary["median_days"]
    quality_columns[3].metric(
        "Median filing lag",
        f"{median_days:.0f} days" if median_days is not None else "N/A",
        help="Days from drilling end to submission; negative date intervals are excluded.",
    )
    p90_days = lag_summary["p90_days"]
    st.caption(
        f"Filing lag across all {lag_summary['total_rows']:,} mapped reports "
        f"from {FIRST_YEAR} on (not just the filters above): "
        f"{lag_summary['valid_pairs']:,} have both dates "
        f"({lag_summary['missing_date_pairs']:,} missing or invalid pairs); "
        f"90th percentile {p90_days:.0f} days. "
        f"{lag_summary['negative_lags']:,} negative intervals are excluded "
        "from lag statistics. The current-year estimate in the chart above "
        "uses last year's filing pattern."
    )

    with st.expander("About this data"):
        st.markdown(
            """
            **Source:** Texas Water Development Board Submitted Drillers Reports.

            Counts represent submitted reports, not active wells, water
            production, or unique drilling sites. Map points are aggregated
            into 0.05-degree grid cells, and proposed use is the use recorded
            on the report. `LocationError=1` is presented as a source flag;
            it is not independently verified as a coordinate error. County
            and statewide totals reflect the selected filters.

            **Current year:** The year-to-date change compares reports
            completed so far this year with reports completed by the same
            date last year *and already filed by that date*, so both sides
            have the same filing delay.
            """
        )

    sync_url(page=page)


# =========================================================
# PAGE 2: COMPANY EXPLORER
# =========================================================

elif page == "Company Explorer":

    st.markdown("### Company intelligence · Momentum and footprints")

    st.write(
        "Explore where reported drilling companies operate, "
        "how their activity changes over time, and which "
        "licensed drillers are associated with their reports."
    )

    try:
        spatial, county_year, drillers = load_company_data(combine_names, exclude_location_error)
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()

    # -----------------------------------------------------
    # COMPANY SELECTOR
    # -----------------------------------------------------

    company_totals = (
        spatial.groupby("company_name")["distinct_reports"]
        .sum()
        .sort_values(ascending=False)
    )

    momentum, momentum_snap = company_momentum(combine_names, exclude_location_error)
    window_label = (
        f"{(momentum_snap - pd.DateOffset(years=1)):%b %Y}–"
        f"{momentum_snap:%b %Y}"
    )
    # List companies by recent activity first, then lifetime volume.
    recent_order = momentum["last_12m"].reindex(company_totals.index).fillna(0)
    companies = (
        pd.DataFrame({"recent": recent_order, "total": company_totals})
        .sort_values(["recent", "total"], ascending=False)
        .index.tolist()
    )

    if not companies:
        st.info("No company activity is available in the processed data.")
        st.stop()

    # -----------------------------------------------------
    # MARKET MOVERS (statewide)
    # -----------------------------------------------------

    with st.expander(f"Market movers · last 12 months ({window_label})",
                     expanded=True):
        movers = momentum[
            (momentum["last_12m"] >= 20) | (momentum["prior_12m"] >= 20)
        ]
        grow_col, quiet_col = st.columns(2)
        mover_columns = {
            "company_name": "Company",
            "last_12m": st.column_config.NumberColumn("Last 12 mo",
                                                      format="%d"),
            "prior_12m": st.column_config.NumberColumn("Prior 12 mo",
                                                       format="%d"),
            "change": st.column_config.NumberColumn("Change", format="%+d"),
            "pct_change": st.column_config.NumberColumn("Change %",
                                                        format="percent"),
        }
        growers = movers.nlargest(10, "change").reset_index(
            names="company_name")
        pullers = movers.nsmallest(10, "change").reset_index(
            names="company_name")

        def _pick(table_key, names):
            def callback():
                event = st.session_state.get(table_key)
                try:
                    row = event["selection"]["rows"][0]
                except (KeyError, IndexError, TypeError):
                    return
                if names[row] in companies:
                    st.session_state["company_selection"] = names[row]
            return callback

        with grow_col:
            st.markdown("**Fastest-growing**")
            st.dataframe(
                growers, hide_index=True, width="stretch",
                column_config=mover_columns, key="movers_up",
                on_select=_pick("movers_up", growers["company_name"].tolist()),
                selection_mode="single-row",
            )
        with quiet_col:
            st.markdown("**Biggest pullbacks**")
            st.dataframe(
                pullers, hide_index=True, width="stretch",
                column_config=mover_columns, key="movers_down",
                on_select=_pick("movers_down",
                                pullers["company_name"].tolist()),
                selection_mode="single-row",
            )
        st.caption(
            "Select a row to open that company below. Companies with at "
            "least 20 reports in either window. The prior "
            "window counts only reports already filed a year ago, so both "
            "windows have the same filing delay. Report counts are a proxy "
            "for activity, not revenue."
        )

    st.sidebar.header("Company selection")

    drop_invalid_state("company_selection", companies)
    st.session_state.setdefault("company_selection", companies[0])
    selected_company = st.sidebar.selectbox(
        "Search reported company names",
        options=companies,
        key="company_selection",
    )

    st.sidebar.caption(
        f"{len(companies):,} distinct reported company names"
    )

    # -----------------------------------------------------
    # FILTERS
    # -----------------------------------------------------

    company_data = spatial[
        spatial["company_name"] == selected_company
    ].copy()

    company_county_year = county_year[
        county_year["company_name"] == selected_company
    ].copy()

    company_drillers = drillers[
        drillers["company_name"] == selected_company
    ].copy()

    min_year = int(company_data["year"].min())
    max_year = int(company_data["year"].max())

    if min_year < max_year:
        year_range = st.sidebar.slider(
            "Completion year",
            min_value=min_year,
            max_value=max_year,
            value=(max(min_year, CORE_START_YEAR), max_year),
            key=f"company_year_{selected_company}",
        )
    else:
        year_range = (min_year, max_year)

    selected_uses = use_filter(
        company_data["proposed_use"].unique(),
        f"company_uses_{selected_company}",
    )

    selected_counties = st.sidebar.multiselect(
        "County",
        options=sorted(company_data["county"].unique()),
        placeholder="All counties",
        help="Leave empty to include all counties for this company.",
        key=f"company_counties_{selected_company}",
    )

    county_filter = (
        company_data["county"].isin(selected_counties)
        if selected_counties
        else True
    )

    filtered = company_data[
        (company_data["year"] >= year_range[0])
        & (company_data["year"] <= year_range[1])
        & (company_data["proposed_use"].isin(selected_uses))
        & county_filter
    ].copy()

    # -----------------------------------------------------
    # COMPANY METRICS
    # -----------------------------------------------------

    total_reports = int(filtered["distinct_reports"].sum())

    counties = filtered["county"].nunique()

    geographic_cells = (
        filtered[["latitude", "longitude"]]
        .drop_duplicates()
        .shape[0]
    )

    years_active = filtered["year"].nunique()

    st.subheader(selected_company)
    _, name_variants = company_name_mapping(combine_names)
    variants = [
        v for v in name_variants.get(selected_company, [])
        if v != selected_company
    ]
    entity_info = load_entity_summary() if combine_names else pd.DataFrame()
    if not entity_info.empty and selected_company in entity_info.index:
        info = entity_info.loc[selected_company]
        if isinstance(info.get("taxpayer_number"), str):
            st.success(
                f"✓ Texas business on record: "
                f"**{display_case(info['legal_name'])}** "
                f"({info['taxpayer_city'].title()}) · Comptroller taxpayer "
                f"{info['taxpayer_number']}"
                + (f" · Secretary of State file {info['sos_file_number']}"
                   if isinstance(info.get("sos_file_number"), str) else "")
            )
        else:
            st.caption(
                "No match in the Comptroller's active franchise-taxpayer "
                "list. Sole proprietors, out-of-state firms, and businesses "
                "no longer active don't appear there."
            )
    if variants:
        shown = ", ".join(f"“{v}”" for v in variants[:8])
        more = f" and {len(variants) - 8} more" if len(variants) > 8 else ""
        st.caption(f"Also reported as: {shown}{more}.")

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Reports", f"{total_reports:,}")
    c2.metric("Counties", f"{counties:,}")
    c3.metric("Map cells", f"{geographic_cells:,}")
    c4.metric("Active years", f"{years_active:,}")

    company_rank = int(
        company_totals.rank(method="min", ascending=False)[selected_company]
    )
    recent_n = int(momentum["last_12m"].get(selected_company, 0))
    prior_n = int(momentum["prior_12m"].get(selected_company, 0))
    recent_rank = (
        int(momentum["last_12m"].rank(method="min", ascending=False)
            [selected_company])
        if recent_n else None
    )
    momentum_text = (
        f"**{recent_n:,}** reports in the last 12 months "
        f"(#{recent_rank} statewide), vs {prior_n:,} in the 12 months "
        "before."
        if recent_n else
        f"**No reports in the last 12 months** ({window_label}); "
        f"{prior_n:,} in the 12 months before."
    )
    st.markdown(f"Recent momentum: {momentum_text}")
    if recent_n or prior_n:
        by_county, by_use = company_change_breakdown(
            report_rows, selected_company, momentum_snap)
        with st.expander("Where the change came from (last 12 months vs "
                         "the 12 before)"):
            left_col, right_col = st.columns(2)
            left_col.dataframe(by_county.head(10).rename_axis("County"),
                               width="stretch")
            right_col.dataframe(by_use.head(10).rename_axis("Proposed use"),
                                width="stretch")
            st.caption("Largest changes first. The earlier window counts only "
                       "reports already filed a year ago.")
    st.caption(
        f"Completion years in the data: {min_year}–{max_year} · "
        f"#{company_rank} of {len(companies):,} company names by lifetime "
        "report volume."
    )
    render_csv_download(
        filtered,
        "company_activity_filtered.csv",
    )
    county_leader = top_category_summary(
        filtered,
        "county",
        "distinct_reports",
    )
    use_leader = top_category_summary(
        filtered,
        "proposed_use",
        "distinct_reports",
    )
    if county_leader and use_leader:
        st.info(
            f"Quick read: {county_leader[0]} County accounts for "
            f"{county_leader[2]:.1f}% of this company's selected reports; "
            f"{use_leader[0]} is its leading proposed use "
            f"({use_leader[2]:.1f}%)."
        )

    # -----------------------------------------------------
    # GEOGRAPHIC FOOTPRINT
    # -----------------------------------------------------

    st.divider()
    st.subheader("Geographic footprint")

    if not filtered.empty:

        footprint = (
            filtered
            .groupby(["latitude", "longitude"], as_index=False)
            .agg(
                distinct_reports=("distinct_reports", "sum"),
                counties=(
                    "county",
                    lambda x: ", ".join(sorted(set(x))),
                ),
            )
        )

        fig = px.scatter_map(
            footprint,
            lat="latitude",
            lon="longitude",
            size="distinct_reports",
            color="distinct_reports",
            color_continuous_scale="Viridis",
            size_max=18,
            hover_data={
                "distinct_reports": ":,",
                "counties": True,
                "latitude": False,
                "longitude": False,
            },
            labels={
                "distinct_reports": "Submitted reports",
                "counties": "County",
            },
        )

        texas_map_layout(fig)

        show_chart(fig)

    else:
        st.warning("No activity matches the selected filters.")

    # -----------------------------------------------------
    # HISTORICAL ACTIVITY
    # -----------------------------------------------------

    st.divider()
    st.subheader("Activity over time")

    annual = (
        filtered.groupby("year", as_index=False)["distinct_reports"]
        .sum()
    )

    if not annual.empty:

        company_rows = report_rows[
            (report_rows["company_name"] == selected_company)
            & report_rows["proposed_use"].isin(selected_uses)
            & (
                report_rows["county"].isin(selected_counties)
                if selected_counties else True
            )
        ]
        status = render_period_change(
            company_rows, annual, "distinct_reports",
            f"{selected_company} activity", snapshot, year_range,
        )
        annual_bar_chart(annual, "distinct_reports", snapshot, status)

    # -----------------------------------------------------
    # COUNTY FOOTPRINT
    # -----------------------------------------------------

    st.divider()
    st.subheader("County presence")

    county_activity = (
        filtered
        .groupby("county", as_index=False)["distinct_reports"]
        .sum()
        .sort_values("distinct_reports", ascending=False)
    )

    if not county_activity.empty:

        fig = px.bar(
            county_activity.head(20).sort_values("distinct_reports"),
            x="distinct_reports",
            y="county",
            orientation="h",
            labels={
                "distinct_reports": "Submitted reports",
                "county": "County",
            },
        )

        fig.update_layout(height=550)

        show_chart(fig)

    # -----------------------------------------------------
    # PROPOSED USE MIX
    # -----------------------------------------------------

    st.divider()
    st.subheader("Reported activity mix")

    use_mix = (
        filtered.groupby("proposed_use", as_index=False)
        ["distinct_reports"]
        .sum()
        .sort_values("distinct_reports", ascending=False)
    )

    if not use_mix.empty:

        fig = px.bar(
            use_mix,
            x="distinct_reports",
            y="proposed_use",
            orientation="h",
            labels={
                "distinct_reports": "Submitted reports",
                "proposed_use": "Proposed use",
            },
        )

        fig.update_layout(
            height=max(300, len(use_mix) * 35),
        )

        show_chart(fig)

    # -----------------------------------------------------
    # DRILLER RELATIONSHIPS
    # -----------------------------------------------------

    st.divider()
    st.subheader("Reported driller relationships")

    st.caption(
        "Drillers and license numbers recorded on reports "
        "associated with this company name. These are report "
        "associations, not verified employment relationships."
    )

    relationship_data = company_drillers[
        (company_drillers["year"] >= year_range[0])
        & (company_drillers["year"] <= year_range[1])
        & (company_drillers["proposed_use"].isin(selected_uses))
        & (
            company_drillers["county"].isin(selected_counties)
            if selected_counties
            else True
        )
    ]

    if not relationship_data.empty:

        relationship_summary = (
            relationship_data
            .groupby(
                ["driller_name", "license_number"],
                as_index=False,
            )
            .agg(
                distinct_reports=("distinct_reports", "sum"),
                counties=("county", "nunique"),
                first_year=("year", "min"),
                last_year=("year", "max"),
            )
            .sort_values("distinct_reports", ascending=False)
        )
        licenses, tdlr_retrieved = load_tdlr_licenses()
        if licenses:
            relationship_summary["tdlr"] = relationship_summary[
                "license_number"].map(
                lambda n: tdlr_status(n, licenses, snapshot))
            recent_drillers = relationship_summary[
                relationship_summary["last_year"] >= latest_year - 1]
            active = recent_drillers["tdlr"].str.startswith("Active").sum()
            st.markdown(
                f"**{active} of {len(recent_drillers)}** drillers on this "
                f"company's reports since {latest_year - 1} hold an active "
                "TDLR water well license."
            )

        st.dataframe(
            relationship_summary,
            width="stretch",
            hide_index=True,
            column_config={
                "driller_name": "Reported driller",
                "license_number": "License number",
                "distinct_reports": st.column_config.NumberColumn(
                    "Submitted reports",
                    format="%d",
                ),
                "counties": "Counties",
                "first_year": "First year",
                "last_year": "Last year",
                "tdlr": "TDLR license status",
            },
        )
        st.caption(
            "License status from TDLR's All Licenses data"
            + (f" (retrieved {tdlr_retrieved[:10]})" if licenses
               and tdlr_retrieved else "")
            + ". TDLR doesn't publish per-driller enforcement data in bulk; "
            "check disciplinary history with TDLR's license search "
            "(tdlr.texas.gov). A license missing from the current list may "
            "have lapsed or belong to a retired driller."
        )

    else:
        st.info("No driller relationships found for this period.")

    # -----------------------------------------------------
    # DRILLER MOVES
    # -----------------------------------------------------

    st.subheader("Where drillers came from and went")
    joined, left = license_moves(drillers, selected_company)
    join_col, leave_col = st.columns(2)
    with join_col:
        st.markdown(f"**Joined from another company ({len(joined)})**")
        if joined.empty:
            st.caption("None detected.")
        else:
            st.dataframe(joined.head(15), hide_index=True, width="stretch")
    with leave_col:
        st.markdown(f"**Moved to another company ({len(left)})**")
        if left.empty:
            st.caption("None detected.")
        else:
            st.dataframe(left.head(15), hide_index=True, width="stretch")
    st.caption(
        "Inferred from license numbers on reports: a driller with at least "
        "3 reports under each company, where one company's reports end before "
        "the other's begin. Moves between similarly named companies are hidden "
        "as likely name variants. Drillers can work for several companies at once "
        "or subcontract, so these are report patterns, not verified "
        "employment changes."
    )

    sync_url(page=page, company=selected_company)

    with st.expander("About company data"):
        st.markdown(
            """
            With "Resolve company names" on, reported names are grouped into
            companies only with evidence: the project's reviewed names;
            identical names apart from case, punctuation or a legal suffix;
            the same Texas Comptroller taxpayer number; or a near-identical
            spelling filed by the same licensed driller in overlapping years.
            Two names tied to different taxpayers are never merged, and
            spelling similarity alone never merges anything. Uncertain pairs
            sit in `entity_review_queue.csv` for review. A green check means
            the company matched an active Texas franchise taxpayer. Counts are submitted reports associated
            with that name. Driller names and license numbers shown below are
            report associations, not verified employment relationships.
            """
        )

    
# =========================================================
# PAGE 3: COUNTY INTELLIGENCE
# =========================================================

elif page == "County Intelligence":

    st.markdown("### County intelligence · Local market activity")

    st.write(
        "Explore the companies, reported drilling activity, "
        "and changes in local market participation across Texas."
    )

    try:
        spatial, county_year, drillers = load_company_data(combine_names, exclude_location_error)
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()

    counties = sorted(county_year["county"].dropna().unique())
    render_county_comparison(county_year)

    st.sidebar.header("County selection")

    drop_invalid_state("county_selection", counties)
    # Open on a busy county rather than the alphabetically first one.
    st.session_state.setdefault(
        "county_selection", "Harris" if "Harris" in counties else counties[0]
    )
    selected_county = st.sidebar.selectbox(
        "Select a county",
        options=counties,
        key="county_selection",
    )

    county_spatial = spatial[
        spatial["county"] == selected_county
    ].copy()

    county_history_all = county_year[
        county_year["county"] == selected_county
    ].copy()

    selected_uses = use_filter(
        county_spatial["proposed_use"].unique(),
        "county_uses",
    )

    county_activity = (
        county_spatial[
            county_spatial["proposed_use"].isin(selected_uses)
        ]
        if selected_uses
        else county_spatial
    )

    county_history = (
        county_activity.groupby(
            ["year", "company_name"],
            as_index=False,
        )["distinct_reports"]
        .sum()
    )

    min_year = int(county_history_all["year"].min())
    max_year = int(county_history_all["year"].max())

    year_range = st.sidebar.slider(
        "Completion year",
        min_value=min_year,
        max_value=max_year,
        value=(max(min_year, CORE_START_YEAR), max_year),
        key=f"county_year_{selected_county}",
    )


    # First observation is scoped to the selected proposed uses.
    first_seen = (
        county_history.groupby("company_name")["year"]
        .min()
        .rename("first_observed_year")
    )

    filtered = county_history[
        (county_history["year"] >= year_range[0])
        & (county_history["year"] <= year_range[1])
    ].copy()

    filtered_spatial = county_spatial[
        (county_spatial["year"] >= year_range[0])
        & (county_spatial["year"] <= year_range[1])
        & (
            county_spatial["proposed_use"].isin(selected_uses)
            if selected_uses
            else True
        )
    ].copy()

    # -----------------------------------------------------
    # COUNTY METRICS
    # -----------------------------------------------------

    company_totals = (
        filtered.groupby("company_name")["distinct_reports"]
        .sum()
        .sort_values(ascending=False)
    )

    total_reports = int(filtered["distinct_reports"].sum())
    company_count = len(company_totals)

    top_five_share = (
        company_totals.head(5).sum() / total_reports * 100
        if total_reports else 0
    )

    # Entry and exit over the last three years vs the three before.
    # Independent of the year slider so the comparison is always current.
    recent_window = (latest_year - 2, latest_year)
    prior_window = (latest_year - 5, latest_year - 3)
    active_recent = set(county_history.loc[
        county_history["year"].between(*recent_window), "company_name"
    ])
    active_prior = set(county_history.loc[
        county_history["year"].between(*prior_window), "company_name"
    ])
    entered = sorted(
        c for c in active_recent
        if first_seen.get(c, 0) >= recent_window[0]
    )
    went_quiet = sorted(active_prior - active_recent)

    st.subheader(selected_county + " County")

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Reports", f"{total_reports:,}")
    c2.metric(
        "Companies",
        f"{company_count:,}",
        help="Distinct reported company names after name consolidation.",
    )
    c3.metric(
        "Top-5 share",
        f"{top_five_share:.1f}%",
        help="Share of submitted reports attributed to the five highest-reporting company names; not revenue or market share.",
    )
    c4.metric(
        "Entered / went quiet",
        f"{len(entered):,} / {len(went_quiet):,}",
        help=f"Entered: companies whose first report here is in "
             f"{recent_window[0]}–{recent_window[1]}. Went quiet: active in "
             f"{prior_window[0]}–{prior_window[1]} with no reports since. "
             "Based on reported names; not necessarily business openings "
             "or closures.",
    )

    st.caption(
        f"Completion years in the data: {min_year}–{max_year}"
        + (" (wells completed in 2000 were filed from February 2001 on)"
           if min_year <= 2000 else "")
    )
    render_csv_download(
        filtered_spatial,
        "county_spatial_activity_filtered.csv",
    )
    company_leader = top_category_summary(
        filtered_spatial,
        "company_name",
        "distinct_reports",
    )
    use_leader = top_category_summary(
        filtered_spatial,
        "proposed_use",
        "distinct_reports",
    )
    if company_leader and use_leader:
        st.info(
            f"Quick read: {company_leader[0]} leads with "
            f"{company_leader[2]:.1f}% of selected county reports; "
            f"{use_leader[0]} is the leading proposed use "
            f"({use_leader[2]:.1f}%)."
        )

    # -----------------------------------------------------
    # ACTIVITY MAP
    # -----------------------------------------------------

    st.divider()
    st.subheader("Geographic activity")

    if not filtered_spatial.empty:

        footprint = (
            filtered_spatial
            .groupby(["latitude", "longitude"], as_index=False)
            ["distinct_reports"].sum()
        )

        county_coordinates = county_spatial[
            ["latitude", "longitude"]
        ].apply(pd.to_numeric, errors="coerce").dropna()
        center = (
            {
                "lat": float(county_coordinates["latitude"].median()),
                "lon": float(county_coordinates["longitude"].median()),
            }
            if not county_coordinates.empty
            else {"lat": 31.0, "lon": -99.0}
        )

        fig = px.scatter_map(
            footprint,
            lat="latitude",
            lon="longitude",
            size="distinct_reports",
            color="distinct_reports",
            color_continuous_scale="Viridis",
            size_max=18,
            zoom=7.5,
            center=center,
            map_style=basemap(),
            height=480,
            hover_data={
                "distinct_reports": ":,",
                "latitude": False,
                "longitude": False,
            },
            labels={"distinct_reports": "Submitted reports"},
        )

        fig.update_layout(margin={"r": 0, "t": 0, "l": 0, "b": 0})

        show_chart(fig)
        st.caption(
            "Map center is based on the median mapped report location in this "
            "county; displayed activity reflects the selected filters."
        )

    else:
        st.info("No mapped activity matches the selected county and years.")

    # -----------------------------------------------------
    # ACTIVITY OVER TIME
    # -----------------------------------------------------

    st.divider()
    st.subheader("Local activity over time")

    annual = (
        filtered.groupby("year", as_index=False)
        ["distinct_reports"].sum()
    )

    if not annual.empty:

        county_rows = report_rows[
            (report_rows["county"] == selected_county)
            & report_rows["proposed_use"].isin(selected_uses)
        ]
        status = render_period_change(
            county_rows, annual, "distinct_reports",
            f"{selected_county} County activity", snapshot, year_range,
        )
        annual_bar_chart(annual, "distinct_reports", snapshot, status)

    else:
        st.info("No activity matches the selected county and years.")

    # -----------------------------------------------------
    # HOUSING PERMITS COMPARISON
    # -----------------------------------------------------

    st.divider()
    st.subheader("How much home building happens beyond the pipes?")
    st.caption(
        "New **domestic** water wells (homes supplying their own water) per "
        "100 housing units authorized by Census building permits. A high "
        "ratio means much of the county's new housing relies on private "
        "wells. Complete years only."
    )

    MAX_LAG = 2
    try:
        permits = load_building_permits()
    except (FileNotFoundError, ValueError) as exc:
        st.warning(str(exc))
    else:
        last_complete = latest_year - 1
        domestic_all = df[(df["proposed_use"] == "Domestic")
                          & (df["year"] <= last_complete)]
        if exclude_location_error:
            domestic_all = domestic_all.assign(
                report_count=domestic_all["report_count"]
                - domestic_all["location_error_1_reports"]
            )
        domestic = (
            domestic_all[domestic_all["county"] == selected_county]
            .groupby("year")["report_count"].sum().rename("domestic_wells")
        )
        county_permits = permits[
            (permits["county"] == selected_county)
            & (permits["year"] <= last_complete)
        ].set_index("year")["permitted_housing_units"]
        comparison = (
            pd.DataFrame({"permits": county_permits})
            .join(domestic, how="left").fillna({"domestic_wells": 0})
            .loc[lambda d: d.index >= year_range[0]]
        )
        comparison = comparison[comparison.index <= year_range[1]]

        if comparison.empty or comparison["permits"].sum() == 0:
            st.info(
                f"Census publishes no housing-permit counts for "
                f"{selected_county} County in the selected years."
            )
        else:
            recent = comparison.tail(5)
            ratio = (recent["domestic_wells"].sum()
                     / recent["permits"].sum() * 100)
            state_recent = (
                domestic_all[domestic_all["year"].between(
                    recent.index.min(), recent.index.max())]
                ["report_count"].sum()
                / permits[permits["year"].between(
                    recent.index.min(), recent.index.max())]
                ["permitted_housing_units"].sum() * 100
            )
            c1, c2, c3 = st.columns(3)
            c1.metric(
                f"Domestic wells per 100 new homes, "
                f"{int(recent.index.min())}–{int(recent.index.max())}",
                f"{ratio:,.1f}",
            )
            c2.metric("Texas overall", f"{state_recent:,.1f}")
            c3.metric(
                "New housing units authorized",
                f"{int(recent['permits'].sum()):,}",
                help="Same five years, Census Building Permits Survey.",
            )
            comparison["ratio"] = (
                comparison["domestic_wells"]
                / comparison["permits"].where(comparison["permits"] > 0)
                * 100
            )
            fig = px.bar(
                comparison.reset_index(), x="year", y="ratio",
                color_discrete_sequence=[SERIES_COLORS[0]],
                custom_data=["domestic_wells", "permits"],
                labels={"year": "", "ratio": "Domestic wells per 100 new "
                                            "housing units"},
            )
            fig.update_traces(hovertemplate="%{x}: %{y:.1f} "
                              "(%{customdata[0]:,} wells / "
                              "%{customdata[1]:,} units)<extra></extra>")
            fig.add_hline(y=state_recent, line_dash="dash",
                          line_color=NEUTRAL, annotation_text="Texas",
                          annotation_position="top left")
            fig.update_layout(height=320)
            fig.update_xaxes(tickformat="d")
            show_chart(fig)

            # Lead/lag, reported only when it is strong.
            changes = comparison[["domestic_wells", "permits"]].reindex(
                range(int(comparison.index.min()),
                      int(comparison.index.max()) + 1)
            ).diff()
            best = None
            for lag in range(-MAX_LAG, MAX_LAG + 1):
                pair = pd.DataFrame({
                    "wells": changes["domestic_wells"],
                    "permits": changes["permits"].shift(-lag),
                }).dropna()
                if len(pair) >= 10 and pair.std().min() > 0:
                    r = pair["wells"].corr(pair["permits"])
                    if best is None or abs(r) > abs(best[1]):
                        best = (lag, r, len(pair))
            if best and abs(best[1]) >= 0.5:
                lag, r, n = best
                story = (
                    f"domestic drilling tends to move about {lag} year(s) "
                    "**before** housing permits" if lag > 0 else
                    f"domestic drilling tends to follow housing permits by "
                    f"about {-lag} year(s)" if lag < 0 else
                    "domestic drilling and housing permits tend to rise and "
                    "fall in the same year"
                )
                st.info(f"Quick read: in {selected_county} County, {story} "
                        f"(r = {r:+.2f} on year-to-year changes, {n} year "
                        "pairs). Exploratory, not a forecast.")
            st.caption(
                "Housing units authorized: Census Building Permits Survey, "
                "annual county files. Permits are mostly issued in cities "
                "where homes connect to utilities, so urban counties show "
                "low ratios."
            )

    # -----------------------------------------------------
    # COMPANY LANDSCAPE
    # -----------------------------------------------------

    st.divider()
    st.subheader("Companies operating in the county")

    leaders = (
        filtered.groupby("company_name", as_index=False)
        ["distinct_reports"].sum()
        .sort_values("distinct_reports", ascending=False)
    )

    if not leaders.empty:

        fig = px.bar(
            leaders.head(15).sort_values("distinct_reports"),
            x="distinct_reports",
            y="company_name",
            orientation="h",
            labels={
                "company_name": "Company",
                "distinct_reports": "Submitted reports",
            },
        )

        fig.update_layout(height=500)

        show_chart(fig)

    else:
        st.info("No reporting companies match the selected county and years.")

    # -----------------------------------------------------
    # MARKET CONCENTRATION OVER TIME
    # -----------------------------------------------------

    st.divider()
    st.subheader("Is the local drilling market consolidating?")

    MIN_CONCENTRATION_REPORTS = 30
    yearly_shares = filtered.copy()
    yearly_shares["share"] = (
        yearly_shares["distinct_reports"]
        / yearly_shares.groupby("year")["distinct_reports"].transform("sum")
    )
    concentration = (
        yearly_shares.sort_values("share", ascending=False)
        .groupby("year")
        .agg(
            reports=("distinct_reports", "sum"),
            companies=("company_name", "nunique"),
            top5_share=("share", lambda v: v.head(5).sum()),
            hhi=("share", lambda v: float((v * 100).pow(2).sum())),
        )
        .reset_index()
    )
    concentration = concentration[
        concentration["reports"] >= MIN_CONCENTRATION_REPORTS
    ]

    if len(concentration) >= 4:
        fig = px.line(
            concentration, x="year", y="top5_share", markers=True,
            custom_data=["hhi", "reports", "companies"],
            labels={"year": "Completion year",
                    "top5_share": "Top-5 company share of reports"},
            color_discrete_sequence=[SERIES_COLORS[0]],
        )
        fig.update_traces(
            line_width=2, marker_size=8,
            hovertemplate="%{x}: top 5 = %{y:.0%}<br>HHI %{customdata[0]:,.0f}"
                          " · %{customdata[1]:,} reports · "
                          "%{customdata[2]:,} companies<extra></extra>",
        )
        fig.update_layout(height=360)
        fig.update_yaxes(tickformat=".0%", range=[0, 1.02])
        fig.update_xaxes(tickformat="d")
        show_chart(fig)

        complete = concentration[concentration["year"] < latest_year]
        if len(complete) >= 6:
            early = complete.head(3)
            late = complete.tail(3)
            hhi_early, hhi_late = early["hhi"].mean(), late["hhi"].mean()
            hhi_change = (hhi_late - hhi_early) / hhi_early
            share_delta = (
                late["top5_share"].mean() - early["top5_share"].mean()
            )
            # Either measure moving materially counts; HHI by 15%+ or the
            # top-5 share by 5+ points.
            if hhi_change >= 0.15 or share_delta >= 0.05:
                verb = "more concentrated"
            elif hhi_change <= -0.15 or share_delta <= -0.05:
                verb = "less concentrated"
            else:
                verb = "about as concentrated"
            st.info(
                f"Quick read: in {int(late['year'].min())}–"
                f"{int(late['year'].max())} the five busiest companies filed "
                f"{late['top5_share'].mean():.0%} of reports, vs "
                f"{early['top5_share'].mean():.0%} in "
                f"{int(early['year'].min())}–{int(early['year'].max())}. "
                f"The market looks **{verb}**: HHI moved from "
                f"{hhi_early:,.0f} to {hhi_late:,.0f} ({hhi_change:+.0%})."
            )
        st.caption(
            "Top-5 share and the Herfindahl-Hirschman Index (HHI, 0–10,000; "
            "shown on hover) are computed from report counts per company "
            f"name in each year with at least {MIN_CONCENTRATION_REPORTS} "
            "reports. They describe report share, not revenue or market "
            "power. Name variants affect both, so keep \"Resolve company "
            "names\" on."
        )
    else:
        st.info(
            "Too few years with at least "
            f"{MIN_CONCENTRATION_REPORTS} reports to chart concentration."
        )

    # -----------------------------------------------------
    # ENTRY AND EXIT
    # -----------------------------------------------------

    st.divider()
    st.subheader("Who's arriving and who's gone quiet?")
    st.caption(
        f"Entered: first report in this county (selected uses) in "
        f"{recent_window[0]}–{recent_window[1]}. Went quiet: reported here in "
        f"{prior_window[0]}–{prior_window[1]} but not since. {latest_year} is "
        "partial, and recent reports may still be filed, so a company may "
        "look quiet for a few months before its reports arrive."
    )

    window_counts = (
        county_history.assign(window=np.select(
            [county_history["year"].between(*recent_window),
             county_history["year"].between(*prior_window)],
            ["recent", "prior"], default="",
        ))
        .query("window != ''")
        .pivot_table(index="company_name", columns="window",
                     values="distinct_reports", aggfunc="sum", fill_value=0)
    )
    for col in ("recent", "prior"):
        if col not in window_counts:
            window_counts[col] = 0

    enter_col, quiet_col = st.columns(2)
    with enter_col:
        st.markdown(f"**Entered ({len(entered)})**")
        if entered:
            table = (
                window_counts.loc[entered, ["recent"]]
                .join(first_seen)
                .sort_values("recent", ascending=False)
                .reset_index()
            )
            st.dataframe(
                table, width="stretch", hide_index=True,
                column_config={
                    "company_name": "Company",
                    "recent": st.column_config.NumberColumn(
                        f"Reports {recent_window[0]}–{recent_window[1]}",
                        format="%d"),
                    "first_observed_year": st.column_config.NumberColumn(
                        "First report", format="%d"),
                },
            )
        else:
            st.caption("No new company names in this window.")
    with quiet_col:
        st.markdown(f"**Went quiet ({len(went_quiet)})**")
        if went_quiet:
            last_seen = (
                county_history.groupby("company_name")["year"].max()
                .rename("last_report")
            )
            table = (
                window_counts.loc[went_quiet, ["prior"]]
                .join(last_seen)
                .sort_values("prior", ascending=False)
                .reset_index()
            )
            st.dataframe(
                table, width="stretch", hide_index=True,
                column_config={
                    "company_name": "Company",
                    "prior": st.column_config.NumberColumn(
                        f"Reports {prior_window[0]}–{prior_window[1]}",
                        format="%d"),
                    "last_report": st.column_config.NumberColumn(
                        "Last report", format="%d"),
                },
            )
        else:
            st.caption("No company went quiet in this window.")

    # -----------------------------------------------------
    # DATA NOTES
    # -----------------------------------------------------

    sync_url(page=page, county=selected_county)

    with st.expander("About county intelligence"):

        st.markdown(
            """
            **Sources:** Texas Water Development Board,
            Submitted Drillers Reports.

            **Company activity:** Report counts represent
            submitted drilling reports attributed to reported
            company names after selected name consolidation.

            **Entered / went quiet:** Compares the last three years with
            the three before. Based on reported company names, so this
            doesn't necessarily mean a business opened or closed.

            **Market concentration:** Top-five share measures
            the proportion of submitted reports attributed
            to the five highest-reporting company names. HHI
            sums the squared report shares of every company.
            Neither measures revenue or market share.

            **Housing permits:** Census Building Permits Survey
            annual county files, 2000–2025.

            **Geography:** Report locations are approximate
            and aggregated into grid cells.
            """
        )


# =========================================================
# LAND CHECK AND WATER-LEVEL TRENDS
# =========================================================

elif page == "Land check":
    land_check.render(advanced)

elif page == "Batch & compare":
    batch_page.render()
    sync_url(page=page)

elif page == "Water-level trends":
    groundwater_page.render_trends_page()
    sync_url(page=page)


# =========================================================
# PAGE: WHAT'S NEW
# =========================================================

elif page == "What's New":
    momentum, _ = company_momentum(True, exclude_location_error)
    whats_new.render(snapshot, momentum, exclude_location_error)
    sync_url(page=page)


# =========================================================
# PAGE: TERMS & SOURCES
# =========================================================

elif page == "Terms & sources":
    # The full Terms are a draft awaiting attorney review (see README); the
    # public UI shows the short disclaimer until they're approved.
    terms_path = ROOT / ("docs/TERMS_OF_SERVICE.md"
                         if features.flag("SHOW_DRAFT_TERMS")
                         else "docs/DISCLAIMER.md")
    sources_path = ROOT / "docs/DATA_SOURCES.md"
    terms_tab, sources_tab, method_tab = st.tabs(
        ["Terms of use", "Data sources", "Methodology"])
    with method_tab:
        st.markdown("#### Methodology")
        st.markdown(DATA_NOTE)
        st.markdown(water_context.TREND_RULE_TEXT)
        methodology_page.render_district_coverage()
        st.markdown("#### Cost assumptions")
        st.caption("Every number behind \"Cost to make it buildable\". "
                   "Published prices come from the linked source; \"our "
                   "method\" values are modeling choices explained below.")
        st.dataframe(assumptions_table(), hide_index=True, width="stretch",
                     column_config={"Source": st.column_config.LinkColumn(
                         "Source", display_text="source")})
        method_path = ROOT / "docs/METHODOLOGY_COSTS.md"
        if method_path.exists():
            with st.expander("How each cost line is estimated"):
                st.markdown(public_method_text(method_path.read_text()))
        st.markdown("#### What the Land check flags")
        st.caption("The rules behind the colored statuses and the one-line "
                   "verdict. These are our own assumptions, not legal "
                   "standards.")
        st.dataframe(checks_table(), hide_index=True, width="stretch")
        checks_path = ROOT / "docs/METHODOLOGY_CHECKS.md"
        if checks_path.exists():
            with st.expander("How the Land check decides what to flag"):
                st.markdown(public_method_text(checks_path.read_text()))
    with terms_tab:
        st.markdown(terms_path.read_text() if terms_path.exists()
                    else "Terms not found.")
    with sources_tab:
        methodology_page.render_data_freshness()
        st.markdown(public_sources_text(sources_path.read_text())
                    if sources_path.exists() else "Data sources not found.")
    sync_url(page=page)

