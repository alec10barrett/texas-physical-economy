"""Shared helpers for the Streamlit app: chart config, year defaults,
county labels, proposed-use groups, company-name variants, partial-year
comparisons, shareable URLs, and page navigation behaviour."""

import re
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from matching.names import company_key  # noqa: E402

REPORT_LINKS_PATH = ROOT / "data/processed/map/business/report_business_links.csv"
ER_PATH = ROOT / "data/processed/company_entity_resolution"
COMPANY_NAMES_PATH = ER_PATH / "company_display_names.csv"
ENTITIES_PATH = ER_PATH / "company_entities.csv"
ENTITY_SUMMARY_PATH = ER_PATH / "entity_summary.csv"

# ---------------------------------------------------------
# YEARS
# ---------------------------------------------------------

# TWDB's Submitted Drillers Reports begin in February 2001. A few hundred
# reports carry earlier completion dates; years before FIRST_YEAR have
# fewer than 100 reports statewide and are excluded from the app.
FIRST_YEAR = 2000
CORE_START_YEAR = 2001
MIN_REPORTS_PER_YEAR = 100

# ---------------------------------------------------------
# CHARTS
# ---------------------------------------------------------

CHART_CONFIG = {"scrollZoom": False, "displaylogo": False}
TEXAS_MAP_VIEW = {"center": {"lat": 31.3, "lon": -99.4}, "zoom": 4.9}
TEXAS_MAP_HEIGHT = 540

# Validated reference categorical palette, fixed order; gray = Other.
SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac",
                 "#008a17", "#6a4ce2", "#ec4647"]
NEUTRAL = "#9c9c9c"
PRIMARY = "#257de0"
PRIMARY_LIGHT = "#9dc8f7"
SEQUENTIAL = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]


def show_chart(fig, **kwargs):
    """Render a Plotly figure with scroll-zoom off so wheel scrolling moves
    the page instead of zooming maps and charts."""
    return st.plotly_chart(fig, width="stretch", config=CHART_CONFIG,
                           **kwargs)


def is_dark_theme():
    """True when the viewer's Streamlit theme is dark. Streamlit infers this
    from the app background; outside a running app it's light."""
    try:
        return st.context.theme.type == "dark"
    except Exception:  # no script context (tests, bare imports)
        return False


def basemap(light="carto-positron"):
    """Map tiles that follow the theme: CARTO's dark tiles in dark mode,
    the usual light style otherwise. Both are free and keyless."""
    return "carto-darkmatter" if is_dark_theme() else light


def map_line_color(light, dark="#84b9f3"):
    """Outline and ring colors: the dark blues used on light tiles vanish
    on dark tiles, so dark mode uses a light blue."""
    return dark if is_dark_theme() else light


def texas_map_layout(fig, height=TEXAS_MAP_HEIGHT):
    fig.update_layout(
        map={"style": basemap(), **TEXAS_MAP_VIEW},
        height=height,
        margin={"r": 0, "t": 0, "l": 0, "b": 0},
    )
    return fig


# ---------------------------------------------------------
# COUNTY NAMES
# ---------------------------------------------------------

_COUNTY_SPECIAL = {"DEWITT": "DeWitt", "DE WITT": "DeWitt"}


def county_label(name):
    """One display form for county names everywhere: 'McLennan', 'DeWitt'."""
    if not isinstance(name, str) or not name.strip():
        return "Unknown"
    raw = " ".join(name.strip().split()).removesuffix(" County")
    raw = raw.removesuffix(" COUNTY")
    if raw.upper() in _COUNTY_SPECIAL:
        return _COUNTY_SPECIAL[raw.upper()]
    label = raw.title()
    return re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), label)


def label_counties(series):
    unique = pd.Series(series.dropna().unique())
    mapping = dict(zip(unique, unique.map(county_label)))
    return series.map(mapping).fillna("Unknown")


# ---------------------------------------------------------
# PROPOSED-USE GROUPS
# ---------------------------------------------------------

USE_GROUPS = {
    "Water supply": ["Domestic", "Irrigation", "Stock", "Public Supply",
                     "Industrial"],
    "Environmental & monitoring": ["Monitor", "Environmental Soil Boring",
                                   "Extraction", "De-watering"],
    "Oil & gas support": ["Rig Supply", "Fracking Supply"],
    "Other": ["Test Well", "Injection", "Closed-Loop Geothermal", "Other",
              "Unknown"],
}
USE_GROUP_COLORS = dict(zip(USE_GROUPS, SERIES_COLORS[:3] + [NEUTRAL]))


def use_group(use):
    for group, uses in USE_GROUPS.items():
        if use in uses:
            return group
    return "Other"


def use_filter(options, key, container=None):
    """Compact proposed-use filter: one group selector plus an optional
    narrower pick. Always returns a non-empty list of uses."""
    container = container or st.sidebar
    options = sorted(options)
    group = container.selectbox(
        "Proposed use",
        ["All uses", *USE_GROUPS],
        key=f"{key}_group",
        help="Water supply = domestic, irrigation, stock, public supply, "
             "industrial. Oil & gas support = rig and fracking supply.",
    )
    in_group = (
        options if group == "All uses"
        else [u for u in options if use_group(u) == group]
    )
    if not in_group:
        return options
    detail = container.multiselect(
        "Narrow to specific uses",
        in_group,
        placeholder=f"All {len(in_group)} uses in selection",
        key=f"{key}_detail_{group}",
    )
    return detail or in_group


# ---------------------------------------------------------
# COMPANY NAMES
# ---------------------------------------------------------

@st.cache_data
def company_name_mapping(combine_variants=True):
    """raw reported name -> displayed name, plus displayed -> variants.

    With combine_variants, uses the evidence-based entity resolution
    (src/profiling/build_company_entities.py) when it has been built;
    otherwise falls back to identical matching keys. Without it, only the
    reviewed display-name table is applied.
    """
    if combine_variants and ENTITIES_PATH.exists():
        entities = pd.read_csv(ENTITIES_PATH)
        mapping = dict(zip(entities["raw_company_name"],
                           entities["entity_name"]))
        variants = (
            entities[entities["raw_company_name"] != entities["entity_name"]]
            .groupby("entity_name")["raw_company_name"]
            .agg(lambda v: sorted(set(v)))
            .to_dict()
        )
        return mapping, variants

    names = pd.read_csv(COMPANY_NAMES_PATH)
    names["display"] = names["display_company_name"].fillna(
        names["raw_company_name"]
    )
    if combine_variants:
        names["key"] = names["display"].map(company_key)
        totals = names.groupby(["key", "display"])["distinct_reports"].sum()
        best = (
            totals.reset_index()
            .sort_values(["key", "distinct_reports", "display"],
                         ascending=[True, False, True])
            .drop_duplicates("key")
            .set_index("key")["display"]
        )
        names["final"] = names["key"].map(best)
    else:
        names["final"] = names["display"]
    mapping = dict(zip(names["raw_company_name"], names["final"]))
    variants = (
        names[names["raw_company_name"] != names["final"]]
        .groupby("final")["raw_company_name"]
        .agg(lambda v: sorted(set(v)))
        .to_dict()
    )
    return mapping, variants


@st.cache_data
def load_entity_summary():
    """Entity name -> Comptroller taxpayer details (if matched)."""
    if not ENTITY_SUMMARY_PATH.exists():
        return pd.DataFrame()
    return pd.read_csv(ENTITY_SUMMARY_PATH, dtype=str).set_index(
        "entity_name"
    )


def map_company_names(series, mapping):
    return series.map(mapping).fillna(series)


# ---------------------------------------------------------
# REPORT-LEVEL DATES (partial-year comparisons, filing lag)
# ---------------------------------------------------------

@st.cache_data(show_spinner="Loading report dates…")
def load_report_dates(combine_variants=True):
    if not REPORT_LINKS_PATH.exists():
        raise FileNotFoundError(
            f"Report-level date data not found: {REPORT_LINKS_PATH}"
        )
    rows = pd.read_csv(
        REPORT_LINKS_PATH,
        usecols=["county", "proposed_use", "location_error", "map_eligible",
                 "company_name", "drilling_end_date", "date_submitted"],
        dtype={"county": str, "proposed_use": str, "company_name": str},
    )
    # Same population as the map: map-eligible reports only.
    rows = rows[rows["map_eligible"].astype(str) == "True"].drop(
        columns="map_eligible"
    )
    rows["end"] = pd.to_datetime(rows.pop("drilling_end_date"),
                                 errors="coerce")
    rows["submitted"] = pd.to_datetime(rows.pop("date_submitted"),
                                       errors="coerce")
    rows["county"] = label_counties(rows["county"]).astype("category")
    rows["proposed_use"] = rows["proposed_use"].fillna("Unknown").astype(
        "category"
    )
    mapping, _ = company_name_mapping(combine_variants)
    rows["company_name"] = map_company_names(
        rows["company_name"].fillna("Unknown company"), mapping
    ).astype("category")
    rows["location_error"] = pd.to_numeric(
        rows["location_error"], errors="coerce"
    ).fillna(0).astype(int)
    rows["year"] = rows["end"].dt.year
    return rows


def short_date(ts):
    """'Nov 27' (portable; strftime's %-d is not available on Windows)."""
    return f"{ts:%b} {ts.day}"


def data_snapshot(rows):
    """Latest submission date: what 'current' means for this download."""
    return rows["submitted"].max()


def partial_year_status(rows, snapshot):
    """Compare the current partial year with last year at the same point.

    The prior year is counted only for reports completed by the same
    calendar date AND already filed by then, so both sides carry the same
    filing lag. Also estimates the full current year by scaling with how
    much last year grew after that point.
    """
    year = snapshot.year
    start = pd.Timestamp(year=year, month=1, day=1)
    prior_snap = snapshot - pd.DateOffset(years=1)
    prior_start = pd.Timestamp(year=year - 1, month=1, day=1)

    current = int(((rows["end"] >= start) & (rows["end"] <= snapshot)).sum())
    prior_same_point = int(
        ((rows["end"] >= prior_start) & (rows["end"] <= prior_snap)
         & (rows["submitted"] <= prior_snap)).sum()
    )
    prior_full = int((rows["year"] == year - 1).sum())
    estimate = (
        current * prior_full / prior_same_point
        if prior_same_point >= 20 else None
    )
    return {
        "year": year,
        "through": snapshot,
        "current": current,
        "prior_same_point": prior_same_point,
        "prior_full": prior_full,
        "estimate": estimate,
    }


def render_period_change(rows, annual, value_column, context, snapshot,
                         year_range):
    """'Quick read' change callout that never compares a partial year with
    a full one."""
    if annual.empty:
        return None
    last_selected = int(year_range[1])
    if last_selected >= snapshot.year:
        status = partial_year_status(rows, snapshot)
        if status["prior_same_point"] < 20:
            return status
        change = status["current"] / status["prior_same_point"] - 1
        through = short_date(status["through"])
        st.info(
            f"{context}: **{change:+.1%}** year to date. "
            f"{status['current']:,} reports completed Jan 1–{through}, "
            f"{status['year']}, vs {status['prior_same_point']:,} for the "
            f"same dates in {status['year'] - 1} that had been filed by "
            f"{through}, {status['year'] - 1}."
        )
        return status
    counts = annual.set_index("year")[value_column]
    if last_selected - 1 in counts.index and counts.get(last_selected, 0):
        prev = int(counts.loc[last_selected - 1])
        if prev > 0:
            cur = int(counts.loc[last_selected])
            st.info(
                f"{context}: submitted reports changed "
                f"**{(cur - prev) / prev:+.1%}** ({cur - prev:+,}) from "
                f"{last_selected - 1} to {last_selected}."
            )
    return None


def annual_bar_chart(annual, value_column, snapshot, status=None,
                     y_label="Submitted reports", height=340):
    """Annual bars; the current partial year is shaded lighter and its
    lag-adjusted full-year estimate is drawn as an outlined marker."""
    annual = annual.sort_values("year")
    is_partial = annual["year"] == snapshot.year
    fig = go.Figure()
    fig.add_bar(
        x=annual.loc[~is_partial, "year"],
        y=annual.loc[~is_partial, value_column],
        marker_color=PRIMARY, name="Complete year",
        hovertemplate="%{x}: %{y:,} reports<extra></extra>",
    )
    if is_partial.any():
        through = short_date(snapshot)
        fig.add_bar(
            x=annual.loc[is_partial, "year"],
            y=annual.loc[is_partial, value_column],
            marker_color=PRIMARY_LIGHT,
            name=f"{snapshot.year} so far (through {through})",
            hovertemplate=f"%{{x}} through {through}: %{{y:,}} reports"
                          "<extra></extra>",
        )
        if status and status.get("estimate"):
            fig.add_scatter(
                x=[snapshot.year], y=[status["estimate"]], mode="markers",
                marker=dict(symbol="diamond-open", size=12, color="#0e3d7e",
                            line=dict(width=2)),
                name="Full-year estimate",
                hovertemplate="Estimated full year: %{y:,.0f}<extra></extra>",
            )
    fig.update_layout(
        height=height, barmode="overlay", bargap=0.15,
        xaxis_title=None, yaxis_title=y_label,
        legend=dict(orientation="h", y=1.12, x=0),
        margin=dict(t=40, l=0, r=0, b=0),
    )
    fig.update_xaxes(tickformat="d")
    show_chart(fig)
    if is_partial.any() and status and status.get("estimate"):
        st.caption(
            f"◇ Estimate: {snapshot.year} so far × (final {snapshot.year - 1}"
            f" count ÷ {snapshot.year - 1} count filed by the same date). "
            "It assumes this year's filing lag matches last year's. "
            "It is an estimate, not a reported count."
        )


# ---------------------------------------------------------
# NAVIGATION: scroll reset and shareable URLs
# ---------------------------------------------------------

def scroll_to_top_on_page_change(page):
    if st.session_state.get("_last_page") == page:
        return
    st.session_state["_last_page"] = page
    components.html(
        """
        <script>
        const doc = window.parent.document;
        const reset = () => {
          for (const sel of ['[data-testid="stMain"]',
                             '[data-testid="stAppViewContainer"]',
                             'section.main']) {
            const el = doc.querySelector(sel);
            if (el) el.scrollTo({top: 0});
          }
          window.parent.scrollTo({top: 0});
        };
        reset(); setTimeout(reset, 150); setTimeout(reset, 600);
        </script>
        """,
        height=0,
    )


# query-param name -> (session_state key, parser)
URL_STATE = {
    "page": ("nav_page", str),
    "county": ("county_selection", str),
    "company": ("company_selection", str),
    "lat": ("gw_lat", float),
    "lon": ("gw_lon", float),
    "radius": ("gw_radius", int),
    "area": ("gw_area", str),
}


def seed_state_from_url():
    """On first load only, copy URL parameters into widget state."""
    if st.session_state.get("_url_seeded"):
        return
    st.session_state["_url_seeded"] = True
    for param, (key, parse) in URL_STATE.items():
        if param in st.query_params:
            try:
                st.session_state[key] = parse(st.query_params[param])
            except (TypeError, ValueError):
                pass
    if "radius" in st.query_params:
        # A link that names a radius reproduces that radius.
        st.session_state["gw_radius_manual"] = True


# Selections that should survive switching pages. Streamlit discards a
# widget's value when its page isn't drawn, so these are mirrored into
# plain session keys and restored when the page is drawn again.
KEPT_WIDGETS = [
    "county_selection", "company_selection", "gw_lat", "gw_lon",
    "gw_radius", "gw_radius_manual", "gw_years", "gw_supply_only",
    "statewide_year",
    "combine_names", "exclude_location_error",
]


def keep_widget_state(keys=KEPT_WIDGETS):
    for key in keys:
        saved = f"_kept_{key}"
        if key in st.session_state:
            st.session_state[saved] = st.session_state[key]
        elif saved in st.session_state:
            st.session_state[key] = st.session_state[saved]


def drop_invalid_state(key, options):
    """Forget a URL-seeded or stale value that isn't a valid option."""
    if key in st.session_state and st.session_state[key] not in options:
        del st.session_state[key]


def sync_url(**params):
    """Write the current view into the URL so it can be shared."""
    wanted = {k: str(v) for k, v in params.items() if v is not None}
    if dict(st.query_params) != wanted:
        st.query_params.from_dict(wanted)


# ---------------------------------------------------------
# COMPANY MOMENTUM (lag-fair 12-month comparison)
# ---------------------------------------------------------

@st.cache_data(show_spinner="Comparing company activity…")
def company_momentum(combine_variants=True, exclude_location_error=True):
    """Reports in the last 12 months vs the 12 months before, where the
    earlier window counts only reports already filed 12 months ago, so
    both windows carry the same filing lag."""
    rows = load_report_dates(combine_variants)
    snap = data_snapshot(rows)
    if exclude_location_error:
        rows = rows[rows["location_error"] == 0]
    year_ago = snap - pd.DateOffset(years=1)
    two_years_ago = snap - pd.DateOffset(years=2)
    recent = rows[(rows["end"] > year_ago) & (rows["end"] <= snap)]
    prior = rows[(rows["end"] > two_years_ago) & (rows["end"] <= year_ago)
                 & (rows["submitted"] <= year_ago)]
    out = pd.DataFrame({
        "last_12m": recent.groupby("company_name", observed=True).size(),
        "prior_12m": prior.groupby("company_name", observed=True).size(),
    }).fillna(0).astype(int)
    out = out[out.index != "Unknown company"]
    out["change"] = out["last_12m"] - out["prior_12m"]
    out["pct_change"] = out["change"] / out["prior_12m"].where(
        out["prior_12m"] > 0
    )
    return out.sort_values("last_12m", ascending=False), snap


def license_moves(drillers, company, min_reports=3):
    """Licensed drillers who moved to or from `company`, inferred from the
    company names on their reports. Requires min_reports with each company
    so one-off subcontracted jobs don't look like moves."""
    known = drillers[~drillers["license_number"].astype(str).isin(
        ["Unknown", "UNKNOWN", "N/A", "nan"]
    )]
    spans = (
        known.groupby(["license_number", "driller_name", "company_name"])
        .agg(first=("year", "min"), last=("year", "max"),
             reports=("distinct_reports", "sum"))
        .reset_index()
    )
    spans = spans[spans["reports"] >= min_reports]
    mine = spans[spans["company_name"] == company]
    others = spans[spans["company_name"] != company]
    pairs = mine.merge(others, on=["license_number"], suffixes=("", "_other"))
    joined = pairs[
        (pairs["last_other"] <= pairs["first"])
        & (pairs["first_other"] < pairs["first"])
    ].sort_values("last_other").drop_duplicates("license_number", keep="last")
    left = pairs[
        (pairs["first_other"] >= pairs["last"])
        & (pairs["first_other"] > pairs["first"])
    ].sort_values("first_other").drop_duplicates("license_number",
                                                 keep="first")
    # Moves between similarly named companies (same first word, e.g.
    # "WEST Drilling" -> "W.E.S.T Inc") are usually one business under
    # name variants, so they are not shown as moves.
    def first_word(name):
        key = company_key(name)
        return key.split()[0] if key else ""

    def distinct_firms(frame, other_col):
        mine_word = first_word(company)
        return frame[frame[other_col].map(first_word) != mine_word]

    joined = distinct_firms(joined, "company_name_other")
    left = distinct_firms(left, "company_name_other")
    joined = joined.rename(columns={
        "driller_name": "Driller", "license_number": "License",
        "company_name_other": "Came from", "first": "First report here",
    })[["Driller", "License", "Came from", "First report here"]]
    left = left.rename(columns={
        "driller_name": "Driller", "license_number": "License",
        "company_name_other": "Moved to", "first_other": "First report there",
    })[["Driller", "License", "Moved to", "First report there"]]
    return (joined.sort_values("First report here", ascending=False),
            left.sort_values("First report there", ascending=False))


# ---------------------------------------------------------
# TDLR LICENSES AND COMPANY CHANGE BREAKDOWN
# ---------------------------------------------------------

@st.cache_data
def load_tdlr_licenses():
    """license number -> (license type, expiration date), from the TDLR
    All Licenses extract saved by src/ingestion/ingest_tdlr_water_well.py."""
    import json
    files = sorted((ROOT / "data/raw").glob("tdlr_water_well_licenses_*.json"))
    if not files:
        return {}, None
    data = json.loads(files[-1].read_text())
    licenses = {}
    for record in data.get("records", []):
        number = str(record.get("license_number", "")).strip()
        expires = pd.to_datetime(
            record.get("license_expiration_date_mmddccyy"), format="%m/%d/%Y",
            errors="coerce")
        if number:
            licenses[number] = (record.get("license_type"), expires)
    retrieved = (data.get("_metadata") or {}).get("retrieved_at_utc")
    return licenses, retrieved


def tdlr_status(license_number, licenses, as_of):
    key = str(license_number).split(".")[0].strip()
    if key not in licenses:
        return "Not in TDLR's current list"
    kind, expires = licenses[key]
    kind = "apprentice" if kind and "Apprentice" in kind else "driller"
    if pd.isna(expires):
        return f"Listed ({kind})"
    word = "Active" if expires >= as_of else "Expired"
    return f"{word} {kind} license, {expires:%m/%Y}"


def company_change_breakdown(rows, company, snap):
    """Last 12 months vs the 12 before (lag-fair), by county and by use."""
    year_ago = snap - pd.DateOffset(years=1)
    two_years_ago = snap - pd.DateOffset(years=2)
    mine = rows[rows["company_name"] == company]
    recent = mine[(mine["end"] > year_ago) & (mine["end"] <= snap)]
    prior = mine[(mine["end"] > two_years_ago) & (mine["end"] <= year_ago)
                 & (mine["submitted"] <= year_ago)]

    def table(column):
        out = pd.DataFrame({
            "Last 12 mo": recent.groupby(column, observed=True).size(),
            "Prior 12 mo": prior.groupby(column, observed=True).size(),
        }).fillna(0).astype(int)
        out["Change"] = out["Last 12 mo"] - out["Prior 12 mo"]
        out = out[(out["Last 12 mo"] > 0) | (out["Prior 12 mo"] > 0)]
        return out.reindex(out["Change"].abs().sort_values(
            ascending=False).index)
    return table("county"), table("proposed_use")


def selected_point_lat_lon(point):
    """Latitude/longitude of a clicked map point from a Streamlit selection
    event. Uses the point's own lat/lon, falling back to customdata, which
    may arrive as a list or as a dict keyed by position ("0", "1") or name."""
    def number(value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if value == value else None  # drop NaN

    if not isinstance(point, dict):
        return None, None
    lat, lon = number(point.get("lat")), number(point.get("lon"))
    if lat is not None and lon is not None:
        return lat, lon
    custom = point.get("customdata")
    if isinstance(custom, dict):
        values = [custom.get(k) for k in ("0", "1")]
        if None in values:
            values = [custom.get(k, custom.get(alt)) for k, alt in
                      (("lat", "latitude"), ("lon", "longitude"))]
        if None in values:
            values = list(custom.values())[:2]
    elif isinstance(custom, (list, tuple)):
        values = list(custom[:2])
    else:
        values = []
    if len(values) == 2:
        return number(values[0]), number(values[1])
    return None, None


def run_in_threads(jobs, max_workers=None, deadline=None):
    """Run {name: zero-arg callable} in parallel and return {name: result or
    the exception raised}. Each worker gets this session's Streamlit
    context, so cached functions work without context warnings.

    deadline: seconds to wait in all. A job still running then comes back
    as a TimeoutError so one slow service can't hold the whole check; it
    keeps running in the background and fills its cache, so a reload
    finds the answer."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, wait

    from streamlit.runtime.scriptrunner import (add_script_run_ctx,
                                                get_script_run_ctx)

    ctx = get_script_run_ctx()

    def call(fn):
        if ctx is not None:
            add_script_run_ctx(threading.current_thread(), ctx)
        try:
            return fn()
        except Exception as exc:  # returned, not raised: callers decide
            return exc

    pool = ThreadPoolExecutor(max_workers=max_workers or len(jobs) or 1)
    futures = {name: pool.submit(call, fn) for name, fn in jobs.items()}
    wait(list(futures.values()), timeout=deadline)
    pool.shutdown(wait=False)
    return {name: (future.result() if future.done() else
                   TimeoutError("timed out waiting for the service"))
            for name, future in futures.items()}
