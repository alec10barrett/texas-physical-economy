"""Regulatory, water-quality, monitored-level, and utility-service context.

Built by src/visualization/build_water_context.py from TWDB (districts,
aquifers, Groundwater Database, public water system service areas) and PUC
(water CCN service areas) data.
"""

from utilities import split_systems
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import geo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from matching.parcels import identify_parcel  # noqa: E402
import water_rules  # noqa: E402
from wording import and_list, plural  # noqa: E402
from common import (  # noqa: E402
    CHART_CONFIG,
    SEQUENTIAL,
    SERIES_COLORS,
    label_counties,
    selected_point_lat_lon,
    show_chart,
    texas_map_layout,
)

CTX = ROOT / "data/processed/water_context"
EARTH_RADIUS_MI = 3958.8

# Health-based or Texas standards used to flag lab results.
LIMITS = {
    "Arsenic": (10.0, "µg/L", "EPA drinking-water limit"),
    "Nitrate (as N)": (10.0, "mg/L", "EPA drinking-water limit"),
    "Fluoride": (4.0, "mg/L", "EPA drinking-water limit"),
    "TDS": (1000.0, "mg/L",
            "Texas secondary standard (taste, scaling; not health-based)"),
}
MIN_QUALITY_RADIUS_MI = 10
MIN_MONITOR_RADIUS_MI = 10
QUALITY_SINCE = 1990


def available():
    return (CTX / "well_context.csv").exists()


def _require(path):
    if not path.exists():
        raise FileNotFoundError(
            f"Water context data not found: {path}. "
            "Run src/visualization/build_water_context.py."
        )
    return path


def _near(data, lat, lon, radius_mi):
    dlat = radius_mi / 69.0
    dlon = radius_mi / (69.0 * max(np.cos(np.radians(lat)), 0.1))
    box = data[data["latitude"].between(lat - dlat, lat + dlat)
               & data["longitude"].between(lon - dlon, lon + dlon)].copy()
    lat1, lon1 = np.radians(lat), np.radians(lon)
    lat2 = np.radians(box["latitude"].to_numpy())
    lon2 = np.radians(box["longitude"].to_numpy())
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    box["distance_mi"] = 2 * EARTH_RADIUS_MI * np.arcsin(np.sqrt(a))
    return box[box["distance_mi"] <= radius_mi]


# ---------------------------------------------------------
# LOADERS
# ---------------------------------------------------------

@st.cache_resource(show_spinner="Loading district and aquifer boundaries…")
def load_boundaries():
    return {
        name: geo.load_polygons(_require(CTX / "boundaries"
                                         / f"{name}.geojson"))
        for name in ["gcd", "major_aquifers", "minor_aquifers", "water_ccn",
                     "pws_service_areas"]
        if (CTX / "boundaries" / f"{name}.geojson").exists()
    }


@st.cache_data
def load_gcd_directory():
    return pd.read_csv(_require(CTX / "gcd_directory.csv"), dtype=str)


@st.cache_data(show_spinner="Loading lab results…")
def load_quality():
    return pd.read_csv(_require(CTX / "gwdb_quality.csv"),
                       dtype={"state_well_number": str})


@st.cache_data(show_spinner="Loading well records…")
def load_gwdb_wells():
    return pd.read_csv(_require(CTX / "gwdb_wells.csv"),
                       dtype={"state_well_number": str})


@st.cache_data(show_spinner="Loading monitored water levels…")
def load_levels():
    return pd.read_csv(
        _require(CTX / "gwdb_levels.csv"),
        dtype={"state_well_number": str, "aquifer": "category"},
    )


@st.cache_data
def load_level_change():
    change = pd.read_csv(_require(CTX / "gwdb_level_change.csv"),
                         dtype={"state_well_number": str})
    change["county"] = label_counties(change["county"])
    return change


@st.cache_data
def load_domestic_growth():
    growth = pd.read_csv(_require(CTX / "domestic_growth_grid.csv"))
    growth["county"] = label_counties(growth["county"])
    for col in ["in_water_ccn", "in_public_water_system"]:
        if col in growth:
            growth[col] = growth[col].astype(str).eq("True")
    return growth


# ---------------------------------------------------------
# SITE CHECK: WHO REGULATES THIS SITE
# ---------------------------------------------------------

RULES_PATH = ROOT / "data/processed/gcd_rules/gcd_rules.json"


@st.cache_data
def load_gcd_rules():
    if not RULES_PATH.exists():
        return {}, {}
    data = json.loads(RULES_PATH.read_text())
    return data.get("districts", {}), data.get("field_labels", {})


def render_district_rules(district_name):
    rules, labels = load_gcd_rules()
    record = rules.get(district_name)
    if not record or not record.get("fields"):
        st.caption(
            "This district's rules aren't in the app's cited rules dataset "
            "yet; check them with the district."
        )
        return
    checked = (record.get("retrieved_at_utc") or "")[:10]
    with st.expander(f"District rules for a new home well (checked "
                     f"{checked})", expanded=True):
        for caution in record.get("cautions", []):
            st.warning(caution)
        for field, label in labels.items():
            for item in record["fields"].get(field, []):
                section = f" ({item['section']})" if item.get("section") else ""
                if item.get("value"):
                    st.markdown(f"**{label}:** {item['value']}{section}")
                    st.caption(f"“{item['quote']}”")
                else:   # quote-only record: no paraphrase to show
                    st.markdown(f"**{label}**{section}")
                    st.caption(f"“{item['quote']}”")
        source = record.get("rules_url")
        title = record.get("rules_document_title") or "District rules"
        adopted = record.get("rules_adopted_or_amended")
        st.caption(
            f"Source: [{title}]({source})"
            + (f", {adopted}" if adopted else "")
            + (". Passages are quoted directly from the district's rules, "
               "with no summary, and checked word for word against its PDF."
               if record.get("quotes_only") else
               ". Summaries are paraphrased; each is backed by the quoted "
               "rule text, checked word for word against the district's PDF.")
            + " Rules change: confirm with the district before drilling."
        )

def _website(url):
    if not isinstance(url, str) or not url.strip():
        return None
    url = url.strip()
    return url if url.startswith("http") else f"https://{url}"


def render_regulation(lat, lon):
    """Render the regulation panel; returns True if a groundwater district
    covers the point."""
    try:
        layers = load_boundaries()
        directory = load_gcd_directory()
    except FileNotFoundError as exc:
        st.caption(str(exc))
        return False

    gcds = geo.locate(layers["gcd"], lon, lat)
    majors = sorted({p["AquiferName"] for p in
                     geo.locate(layers["major_aquifers"], lon, lat)})
    minors = sorted({p["AquiferName"] for p in
                     geo.locate(layers["minor_aquifers"], lon, lat)})
    utilities = geo.locate(layers["water_ccn"], lon, lat)
    systems = geo.locate(layers.get("pws_service_areas", []), lon, lat)

    st.subheader("Who regulates water here?")
    district_col, aquifer_col, utility_col = st.columns(3)

    with district_col:
        st.markdown("**Groundwater district**")
        if not gcds:
            st.markdown(
                "No groundwater conservation district covers this point, so "
                "there are no district permit or spacing rules. State "
                "well-construction standards (TDLR) still apply."
            )
        for gcd in gcds:
            row = directory[directory["DistrictId"] == gcd.get("DistrictId")]
            info = row.iloc[0] if not row.empty else {}
            lines = [f"**{gcd.get('DistrictName')}**"]
            if gcd.get("OfficialName") and gcd.get("OfficialName") != gcd.get(
                    "DistrictName"):
                lines.append(gcd["OfficialName"])
            phone = info.get("Phone") if len(row) else None
            email = info.get("Email") if len(row) else None
            site = _website(info.get("Website")) if len(row) else None
            contact = " · ".join(x for x in [
                phone if isinstance(phone, str) else None,
                email if isinstance(email, str) else None,
                f"[website]({site})" if site else None,
            ] if x)
            if contact:
                lines.append(contact)
            st.markdown("  \n".join(lines))
        if gcds:
            st.caption(
                "Districts set their own registration, spacing, and permit "
                "rules. Call before drilling."
            )

    with aquifer_col:
        st.markdown("**Aquifer**")
        if majors or minors:
            if majors:
                st.markdown("Major: " + ", ".join(f"**{a}**" for a in majors))
            if minors:
                st.markdown("Minor: " + ", ".join(minors))
            st.caption(
                "Aquifers mapped beneath this point (TWDB). Aquifers stack, "
                "so the one a well taps depends on its depth."
            )
        else:
            st.markdown("No TWDB major or minor aquifer is mapped here. "
                        "Wells may still find local water, often less of it.")

    with utility_col:
        st.markdown("**Public water service**")
        names = sorted({s.get("pwsName") for s in systems if s.get("pwsName")}
                       | {u.get("UTILITY") for u in utilities
                          if u.get("UTILITY")})
        if names:
            st.markdown("  \n".join(n.title() for n in names))
            st.caption(
                "Inside a public water system's reported service area: ask "
                "the utility about a connection before drilling a well."
            )
        else:
            st.markdown("Not inside any public water system's service area.")
            st.caption(
                "A private well is likely the only water option here. "
                "Service areas: TWDB Water Service Boundary Viewer and PUC "
                "certificates (CCNs)."
            )
    for gcd in gcds:
        render_district_rules(gcd.get("DistrictName"))
    return bool(gcds)


# ---------------------------------------------------------
# SITE CHECK: THE PROPERTY AT THIS POINT (live parcel lookup)
# ---------------------------------------------------------

EXEMPT_ACRES = 10


@st.cache_data(ttl=24 * 3600, show_spinner="Looking up the parcel…")
def parcel_at(lat, lon):
    return identify_parcel(lat, lon, timeout=15)


def render_parcel(lat, lon, in_gcd):
    st.subheader("The property at this point")
    try:
        parcel = parcel_at(round(lat, 5), round(lon, 5))
    except Exception:  # network or service error: the page still works
        st.caption("The statewide parcel service didn't respond; try again "
                   "later.")
        return
    if parcel is None:
        st.caption(
            "No parcel contains this exact point (it may be in a road or "
            "right-of-way). Click a spot inside the property to check it."
        )
        return

    c1, c2, c3, c4 = st.columns(4)
    acres = parcel.get("acres")
    c1.metric("Tract size", f"{acres:,.1f} acres" if acres else "—",
              help="Legal acreage from the appraisal roll where given, "
                   "otherwise mapped (GIS) area.")
    land = parcel.get("land_value")
    c2.metric("Land value", f"${land:,.0f}" if land else "—",
              help="The appraisal district's value for the land alone, "
                   "without buildings or other improvements.")
    c3.metric("Land use", parcel["land_use"]
              if parcel["land_use"] != "Unknown" else "Not reported",
              help="State property category from the appraisal roll; many "
                   "districts don't publish it in the statewide layer.")
    value = parcel.get("market_value")
    c4.metric("Appraised value", f"${value:,.0f}" if value else "—")

    if in_gcd and acres:
        if acres > EXEMPT_ACRES:
            st.info(
                f"This tract is over {EXEMPT_ACRES} acres. Under Texas Water "
                "Code §36.117, a well used only for a home or livestock on a "
                "tract this size, equipped to pump no more than 25,000 "
                "gallons a day, is exempt from district *permits*. The "
                "district can still require registration and spacing."
            )
        else:
            st.info(
                f"This tract is {EXEMPT_ACRES} acres or smaller, so the "
                "state's automatic permit exemption for home and livestock "
                "wells (Texas Water Code §36.117) does not apply. The "
                "district's own rules decide whether a permit is needed."
            )
    district = (parcel.get("appraisal_district") or "").title()
    st.caption(
        f"Parcel containing the site point: TxGIO StratMap Land Parcels, "
        f"from the {district or 'county appraisal district'}"
        f"{', tax year ' + parcel['tax_year'] if parcel.get('tax_year') else ''}"
        ". A searched address is placed by the Census geocoder and can land "
        "on a neighboring lot. Owner names and addresses are not shown."
    )


# ---------------------------------------------------------
# SITE CHECK: WATER QUALITY (lab samples)
# ---------------------------------------------------------

def local_aquifers(lat, lon, radius, depths):
    """Which aquifer(s) local driller wells most likely tap, by matching
    their depths to GWDB wells nearby (water_rules.match_aquifers)."""
    search = max(radius, MIN_QUALITY_RADIUS_MI)
    near = _near(load_gwdb_wells(), lat, lon, search)
    match = water_rules.match_aquifers(
        list(depths), zip(near["aquifer"], near["well_depth_ft"]))
    match["search_mi"] = search
    return match


def _split_by_aquifer(near, aquifers, other):
    if not aquifers:
        return near
    mask = near["aquifer"].isin(aquifers)
    return near[~mask] if other else near[mask]


def quality_table(lat, lon, radius, include_old=False, aquifers=None,
                  other=False):
    """Latest lab result per nearby GWDB well, summarized per constituent.
    aquifers: keep only samples from these aquifers (other=True keeps the
    rest instead). Returns (table, search radius). The table has display
    columns plus private ones: _share, _n, _above, _first, _last,
    _aquifers."""
    search = max(radius, MIN_QUALITY_RADIUS_MI)
    near = _near(load_quality(), lat, lon, search)
    if not include_old:
        near = near[near["sample_year"] >= QUALITY_SINCE]
    near = _split_by_aquifer(near, aquifers, other)
    rows = []
    for constituent, (limit, unit, basis) in LIMITS.items():
        part = near[near["constituent"] == constituent]
        if part.empty:
            continue
        above = part[(part["value"] > limit) & ~part["below_detection"]]
        names = part["aquifer"].fillna("Unassigned").value_counts()
        first, last = (int(part["sample_year"].min()),
                       int(part["sample_year"].max()))
        rows.append({
            "Constituent": constituent,
            "Wells sampled": len(part),
            "Typical": f"{part['value'].median():,.1f} {unit}",
            "Above limit": f"{len(above)} of {len(part)}",
            "Limit": f"{limit:,.0f} {unit}",
            "Nearest above limit": (
                f"{above['distance_mi'].min():.1f} mi"
                if not above.empty else "—"
            ),
            "Sample years": water_rules.years_text(first, last),
            "Aquifers": ", ".join(names.index[:3]),
            "_share": len(above) / len(part),
            "_n": len(part), "_above": len(above),
            "_first": first, "_last": last,
            "_aquifers": list(names.index),
            "_above_aquifers": sorted(
                above["aquifer"].fillna("Unassigned").unique()),
        })
    return pd.DataFrame(rows), search


def quality_row(row):
    """A table row as the dict water_rules.sample_phrase expects."""
    return {"n": int(row["_n"]), "above": int(row["_above"]),
            "first_year": row["_first"], "last_year": row["_last"],
            "aquifers": list(row["_aquifers"])}


def render_water_quality(lat, lon, radius, driller_flags, aquifers=None):
    st.subheader("Water quality from lab samples nearby")
    include_old = st.toggle(f"Include samples before {QUALITY_SINCE}",
                            value=False, key="gw_quality_old")
    try:
        table, search = quality_table(lat, lon, radius, include_old,
                                      aquifers)
        others, _ = (quality_table(lat, lon, radius, include_old, aquifers,
                                   other=True)
                     if aquifers else (pd.DataFrame(), search))
    except FileNotFoundError as exc:
        st.caption(str(exc))
        return

    which = (f"the {and_list(aquifers)} (the aquifer local driller "
             "wells most likely tap, judged by depth)" if aquifers else
             "any aquifer (we couldn't tell which one local wells tap)")
    if table.empty:
        st.info(
            f"No TWDB lab samples from {which} within {search} mi"
            f"{'' if include_old else f' since {QUALITY_SINCE}'}."
        )
    else:
        st.markdown(f"Wells in {which}:")
        st.dataframe(table[[c for c in table.columns
                            if not c.startswith("_")]],
                     hide_index=True, width="stretch")
        worst = table.sort_values("_share", ascending=False).iloc[0]
        row = quality_row(worst)
        call = water_rules.quality_call(row["n"], row["above"])
        if call in ("often", "some"):
            st.warning(
                f"{worst['Constituent']}: "
                f"{water_rules.sample_phrase(row)} exceeded "
                f"{worst['Limit']}. Test a new well for it."
            )
    if not others.empty:
        st.markdown("Other aquifers nearby (shown for context; a well on "
                    "this tract probably wouldn't draw from them):")
        st.dataframe(others[[c for c in others.columns
                             if not c.startswith("_")]],
                     hide_index=True, width="stretch")
    st.caption(
        f"Latest TWDB Groundwater Database result per well within "
        f"{search} mi (search widened to at least "
        f"{MIN_QUALITY_RADIUS_MI} mi because lab-sampled wells are "
        "sparse). Limits: arsenic, nitrate, fluoride = EPA drinking-water "
        "limits; dissolved solids (TDS) = Texas secondary standard. "
        f"With fewer than {water_rules.rule('quality.min_wells')} sampled "
        "wells we call the data limited. Samples can be decades old; see "
        "the sample years."
    )

    if len(driller_flags):
        counts = (
            driller_flags.str.split("; ").explode().value_counts()
        )
        st.caption(
            "Drillers also flagged problem water nearby: "
            + ", ".join(f"{k} ({v})" for k, v in counts.items()) + "."
        )


# ---------------------------------------------------------
# SITE CHECK: MONITORED WATER LEVELS
# ---------------------------------------------------------

# Mean depth in 2001–2010 vs 2017–2026: period midpoints are 16 years apart.
MONITOR_SPAN_YEARS = 16


def monitoring(lat, lon, radius, aquifers=None):
    """The one rule for monitored wells, used by both the card and the
    chart: GWDB wells within the search radius, in the aquifer(s) local
    wells tap when known. The trend needs min_trend_wells measured in both
    periods; the chart draws wells with min_chart_readings since 2000."""
    search = max(radius, water_rules.rule("monitoring.radius_mi"))
    change = _near(load_level_change(), lat, lon, search)
    levels = _near(load_levels(), lat, lon, search)
    levels = levels[levels["decimal_year"] >= 2000]
    in_change = _split_by_aquifer(change, aquifers, other=False)
    in_levels = _split_by_aquifer(levels, aquifers, other=False)
    counts = in_levels.groupby("state_well_number", observed=True).size()
    chart = counts[counts >= water_rules.rule(
        "monitoring.min_chart_readings")].sort_values(ascending=False)
    summary = None
    if len(in_change) >= water_rules.rule("monitoring.min_trend_wells"):
        median = float(in_change["change_ft"].median())
        summary = {
            "wells": len(in_change),
            "median_change_ft": median,
            "rate_ft_per_year": median / MONITOR_SPAN_YEARS,
            "declined_share": float((in_change["change_ft"] > 0).mean()),
            "search_mi": search,
            "aquifers": list(aquifers or []),
        }
    other_change = _split_by_aquifer(change, aquifers, other=True) \
        if aquifers else change.iloc[0:0]
    other_levels = _split_by_aquifer(levels, aquifers, other=True) \
        if aquifers else levels.iloc[0:0]
    other_ids = set(other_change["state_well_number"]) | set(
        other_levels["state_well_number"])
    other_names = sorted(
        set(other_change["aquifer"].dropna().astype(str))
        | set(other_levels["aquifer"].dropna().astype(str)))
    return {"summary": summary, "search_mi": search,
            "aquifers": list(aquifers or []),
            "trend_wells": len(in_change),
            "chart_wells": list(chart.index[:6]),
            "chart_levels": in_levels[in_levels["state_well_number"]
                                      .isin(chart.index[:6])],
            "other_wells": len(other_ids), "other_aquifers": other_names}


def monitoring_rule_text(search_mi=None):
    search_mi = search_mi or water_rules.rule("monitoring.radius_mi")
    return (f"Monitored wells: TWDB wells within {search_mi:g} mi in the "
            "aquifer local wells tap (when we can tell). A trend needs at "
            f"least {water_rules.rule('monitoring.min_trend_wells')} wells "
            "measured in both 2001–2010 and 2017–2026; the chart shows wells "
            f"with at least {water_rules.rule('monitoring.min_chart_readings')}"
            " readings since 2000.")


def monitored_summary(lat, lon, radius, aquifers=None):
    """Same wells measured in both periods, near the site (or None)."""
    return monitoring(lat, lon, radius, aquifers)["summary"]


# Water-level trend thresholds. Both signals must agree for a confident
# call; when they disagree the trend is "mixed" and flagged for follow-up.
TREND_CHANGE_FT = 5.0        # median change, ft, counts as a real move
TREND_DECLINED_HIGH = 0.65   # share of wells declining: "most declined"
TREND_DECLINED_LOW = 0.35    # share of wells declining: "most rose"


def water_level_trend(monitored, margin_years=None):
    """Classify a monitored_summary() into one result used by every place
    that talks about the trend. Returns None if there's no summary."""
    if not monitored:
        return None
    change = monitored["median_change_ft"]
    share = monitored["declined_share"]
    big_drop = change >= TREND_CHANGE_FT
    big_rise = change <= -TREND_CHANGE_FT
    most_down = share >= TREND_DECLINED_HIGH
    most_up = share <= TREND_DECLINED_LOW
    if big_drop and most_down:
        kind, status = "falling", ("problem" if margin_years is not None
                                   and margin_years < 30 else "check")
        headline = "Water levels are falling here."
    elif big_rise and most_up:
        kind, status, headline = "rising", "good", \
            "Water levels have risen here."
    elif not big_drop and not big_rise and not most_down:
        kind, status, headline = "steady", "good", \
            "Water levels have held roughly steady."
    else:
        kind, status = "mixed", "check"
        if most_down and not big_drop:
            headline = ("Water levels are slipping: small typical change, "
                        "but most wells declined.")
        elif big_drop:
            headline = ("Water levels fell on average, but not "
                        "everywhere.")
        else:
            headline = "Mixed signals on water levels."
    direction = "deeper" if change > 0 else "shallower"
    aquifers = monitored.get("aquifers") or []
    where = f" in the {and_list(aquifers)}" if aquifers else ""
    search_mi = monitored.get("search_mi")
    area = (f"within {search_mi:g} mi" if search_mi is not None
            else "in the county")
    detail = (f"In {monitored['wells']} state-monitored wells{where} {area}, "
              f"water is typically "
              f"{abs(change):,.0f} ft {direction} now than in 2001–2010, "
              f"and {share:.0%} of those wells declined.")
    return {"kind": kind, "status": status, "headline": headline,
            "detail": detail, "change_ft": change, "declined_share": share,
            "wells": monitored["wells"], "search_mi": monitored["search_mi"]}


TREND_RULE_TEXT = (
    f"Falling = typical change at least {TREND_CHANGE_FT:g} ft deeper and at "
    f"least {TREND_DECLINED_HIGH:.0%} of wells declined; rising = the "
    f"reverse; steady = typical change under {TREND_CHANGE_FT:g} ft and "
    f"under {TREND_DECLINED_HIGH:.0%} declined. Anything else is mixed.")


# ---------------------------------------------------------
# NEW-WELL REPORTS VS MONITORED WELLS
# ---------------------------------------------------------
# Driller reports give one water level per well, taken when it was finished.
# Each year's reports are different wells, so their median moves when
# drilling goes deeper or to other spots, even if the water table doesn't.
# The monitored-well trend stays the basis for "will it last"; these helpers
# say so in the same place when the two disagree.

def new_well_shift(near, year_range, radius=None):
    """Median depth to water in driller reports, first vs last
    new_wells.window_years of the report years (the same comparison the
    new-well chart states), plus the all-years median used as the typical
    depth to water. None when either window has too few reports."""
    window = int(water_rules.rule("new_wells.window_years"))
    need = water_rules.rule("new_wells.min_reports")
    data = near[~near["artesian"].astype(bool)].dropna(
        subset=["static_level_ft", "year"])
    y0, y1 = int(year_range[0]), int(year_range[1])
    if data.empty or y1 - y0 < 2 * window:
        return None
    early_w, recent_w = (y0, y0 + window - 1), (y1 - window + 1, y1)
    early = data[data["year"].between(*early_w)]
    recent = data[data["year"].between(*recent_w)]
    if len(early) < need or len(recent) < need:
        return None

    def depth(rows):
        d = rows["total_depth_ft"].dropna()
        return float(d.median()) if len(d) else None
    early_ft = float(early["static_level_ft"].median())
    recent_ft = float(recent["static_level_ft"].median())
    return {
        "early_years": early_w, "recent_years": recent_w,
        "early_n": len(early), "recent_n": len(recent),
        "early_ft": early_ft, "recent_ft": recent_ft,
        "shift_ft": recent_ft - early_ft,
        "early_depth_ft": depth(early), "recent_depth_ft": depth(recent),
        "all_ft": float(data["static_level_ft"].median()),
        "all_n": len(data),
        "all_years": (int(data["year"].min()), int(data["year"].max())),
        "radius": radius,
    }


def new_well_gap(shift, trend=None):
    """True when new-well reports moved a lot (new_wells.big_shift_ft) and,
    if there's a monitored trend, by that much more than monitored wells."""
    if not shift:
        return False
    big = water_rules.rule("new_wells.big_shift_ft")
    if abs(shift["shift_ft"]) < big:
        return False
    return trend is None or abs(shift["shift_ft"] - trend["change_ft"]) >= big


def _years(span):
    return water_rules.years_text(*span)


def new_well_note(shift, trend=None):
    """One plain paragraph that puts the new-well change next to the
    monitored trend, or None when there's nothing to reconcile. Used by the
    'Will the water last?' card, the report and the new-well chart."""
    if not new_well_gap(shift, trend):
        return None
    deeper = shift["shift_ft"] > 0
    word = "deeper" if deeper else "shallower"
    where = (f" within {shift['radius']:g} mi" if shift.get("radius")
             else " nearby")
    seen = (f"Wells drilled{where} in {_years(shift['recent_years'])} "
            f"reported water at about {shift['recent_ft']:,.0f} ft, versus "
            f"{shift['early_ft']:,.0f} ft for wells drilled in "
            f"{_years(shift['early_years'])}.")
    d0, d1 = shift.get("early_depth_ft"), shift.get("recent_depth_ft")
    drilled = ""
    if d0 and d1 and (d1 > d0) == deeper and abs(d1 - d0) >= 10:
        drilled = (f" Here the newer wells were also drilled "
                   f"{'deeper' if deeper else 'shallower'}: typically "
                   f"{d1:,.0f} ft, versus {d0:,.0f} ft.")
    lo, hi = sorted((shift["early_ft"], shift["recent_ft"]))
    typical = (f" The typical depth to water of about "
               f"{shift['all_ft']:,.0f} ft shown elsewhere is the middle of "
               f"all {shift['all_n']:,} reports from "
               f"{_years(shift['all_years'])}"
               + (", so it sits between the two." if lo <= shift["all_ft"]
                  <= hi else "."))
    why = ("Each new well is a different well, measured once when it was "
           "finished, so this figure moves when people drill "
           f"{word} or in different spots")
    if trend is None:
        change = "fall" if deeper else "rise"
        return (f"{seen} {why}, not only when water levels {change}."
                f"{drilled} With no monitored-well trend to compare, we "
                f"can't tell which it is here.{typical}")
    return (f"{seen} That doesn't mean the water table "
            f"{'dropped' if deeper else 'rose'} "
            f"{abs(shift['shift_ft']):,.0f} ft. {why}.{drilled} The "
            "state-monitored wells, the same wells measured again and "
            "again, don't show that change, and they're the better guide to "
            f"whether levels are changing.{typical}")


def regulation_facts(lat, lon):
    layers = load_boundaries()
    pws_available = "pws_service_areas" in layers
    ccn_available = "water_ccn" in layers
    pws_areas = geo.locate(layers.get("pws_service_areas", []), lon, lat)
    utilities = geo.locate(layers.get("water_ccn", []), lon, lat)
    connectable, institutional = split_systems(sorted(
        {s.get("pwsName") for s in pws_areas if s.get("pwsName")}
        | {u.get("UTILITY") for u in utilities if u.get("UTILITY")}))
    return {
        "gcds": [p.get("DistrictName")
                 for p in geo.locate(layers.get("gcd", []), lon, lat)],
        "majors": sorted({p["AquiferName"] for p in
                          geo.locate(layers.get("major_aquifers", []),
                                     lon, lat)}),
        "minors": sorted({p["AquiferName"] for p in
                          geo.locate(layers.get("minor_aquifers", []),
                                     lon, lat)}),
        "systems": connectable,
        # Mapped, but an institution's own system (prison, school, base):
        # not counted as public water a buyer can connect to.
        "institutional_systems": institutional,
        "pws_service_areas": [
            {"name": p.get("pwsName"), "id": p.get("PWSId"),
             "status": p.get("STATUS"), "survey_year": p.get("surveyYear"),
             "source": p.get("Source")}
            for p in pws_areas if p.get("pwsName")
        ],
        "service_area_layers": {
            "twdb_public_water": pws_available,
            "puc_water_ccn": ccn_available,
        },
    }


def render_monitored_levels(lat, lon, radius, aquifers=None):
    st.subheader("Monitored water levels nearby")
    try:
        M = monitoring(lat, lon, radius, aquifers)
    except FileNotFoundError as exc:
        st.caption(str(exc))
        return
    where = (f"in the {and_list(M['aquifers'])} " if M["aquifers"]
             else "")
    other = (f" {plural(M['other_wells'], 'monitored well')} in other "
             f"aquifers ({and_list(M['other_aquifers'])}) "
             f"{'is' if M['other_wells'] == 1 else 'are'} not used: "
             f"{'it doesn’t' if M['other_wells'] == 1 else 'they don’t'} "
             "track the water a well here would draw."
             if M["other_wells"] else "")

    trend = water_level_trend(M["summary"])
    if trend:
        icon = {"good": "🟢", "check": "🟡", "problem": "🔴"}[trend["status"]]
        st.info(f"{icon} **{trend['headline']}** {trend['detail']}")
        st.caption(TREND_RULE_TEXT)
    elif M["chart_wells"]:
        st.info(f"Too few monitored wells {where}for a trend "
                f"({M['trend_wells']} measured in both periods).")
    else:
        st.info(f"No state-monitored wells {where}with repeated "
                f"measurements within {M['search_mi']:g} mi.{other}")
        st.caption(monitoring_rule_text(M["search_mi"]))
        return

    if M["chart_wells"]:
        shown = M["chart_levels"].sort_values("decimal_year").copy()
        labels = (
            shown.groupby("state_well_number", observed=True)
            .agg(aquifer=("aquifer", "first"), dist=("distance_mi", "first"))
        )
        shown["well"] = shown["state_well_number"].map(
            lambda w: f"{w} · {labels.loc[w, 'aquifer']} · "
                      f"{labels.loc[w, 'dist']:.1f} mi"
        )
        order = [shown.loc[shown["state_well_number"] == w, "well"].iloc[0]
                 for w in M["chart_wells"]]
        fig = px.line(
            shown, x="decimal_year", y="depth_ft", color="well",
            markers=True, category_orders={"well": order},
            color_discrete_sequence=SERIES_COLORS,
            labels={"decimal_year": "", "depth_ft": "Feet below surface",
                    "well": "Monitored well · aquifer · distance"},
        )
        fig.update_traces(line_width=2, marker_size=5,
                          hovertemplate="%{y:,.0f} ft<extra>%{fullData.name}"
                                        "</extra>")
        fig.update_yaxes(autorange="reversed")
        fig.update_layout(height=380, legend=dict(orientation="h", y=-0.15,
                                                  title=None),
                          margin=dict(t=10, l=0, r=0, b=0))
        show_chart(fig)
    st.caption(
        "TWDB Groundwater Database measurements, the same wells measured "
        "over time, so this tracks real change in the aquifer. The new-well "
        "chart below is different wells each year, so its median can move a "
        "lot when drilling goes deeper or to other spots, even when these "
        "wells don't. " + monitoring_rule_text(M["search_mi"]) + other
    )


# ---------------------------------------------------------
# STATEWIDE: MONITORED CHANGE BY COUNTY
# ---------------------------------------------------------

@st.cache_data
def county_monitored_change(min_wells=5):
    change = load_level_change()
    return (
        change.groupby("county")["change_ft"]
        .agg(monitored_change_ft="median", monitored_wells="size")
        .query("monitored_wells >= @min_wells")
        .reset_index()
    )


# ---------------------------------------------------------
# STATEWIDE: GROWTH OUTSIDE UTILITY SERVICE
# ---------------------------------------------------------

def _open_site_check_from_map():
    """Map click on a growth hotspot: move the Land check there and open it."""
    event = st.session_state.get("growth_map")
    try:
        point = event["selection"]["points"][0]
    except (KeyError, IndexError, TypeError):
        return
    lat, lon = selected_point_lat_lon(point)
    if lat is None or lon is None:
        return
    for key, value in (("gw_lat", round(float(lat), 4)),
                       ("gw_lon", round(float(lon), 4))):
        st.session_state[key] = value
        st.session_state[f"_kept_{key}"] = value
    st.session_state["gw_site_label"] = (
        st.session_state["gw_lat"], st.session_state["gw_lon"],
        "growth hotspot from the statewide map",
    )
    st.session_state["gw_site_mode"] = "tract"
    st.session_state["nav_page"] = "Land check"


def render_growth_outside_utilities(latest_year):
    try:
        growth = load_domestic_growth()
    except FileNotFoundError as exc:
        st.caption(str(exc))
        return

    recent = (latest_year - 5, latest_year - 1)
    earlier = (recent[0] - 10, recent[1] - 10)
    label_recent = f"{recent[0]}–{recent[1]}"
    label_earlier = f"{earlier[0]}–{earlier[1]}"

    st.subheader("Where is growth outrunning water utilities?")
    st.write(
        "Every new **domestic** well is a home supplying its own water. "
        "Mapping them against public water systems' service areas shows "
        "where homes are going up beyond the pipes, usually before the "
        "growth shows in other data."
    )

    served_col = ("in_public_water_system"
                  if "in_public_water_system" in growth else "in_water_ccn")
    outside = growth[~growth[served_col]]
    cells = (
        outside[outside["year"].between(*recent)]
        .groupby(["grid_latitude", "grid_longitude"], as_index=False)
        ["domestic_wells"].sum()
    )
    by_period = lambda d, period: (  # noqa: E731
        d[d["year"].between(*period)].groupby("county")["domestic_wells"].sum()
    )
    county = pd.DataFrame({
        "outside_recent": by_period(outside, recent),
        "outside_earlier": by_period(outside, earlier),
        "all_recent": by_period(growth, recent),
    }).fillna(0)
    county = county[county["outside_recent"] > 0]
    county["share_outside"] = county["outside_recent"] / county["all_recent"]
    county["change"] = county["outside_recent"] - county["outside_earlier"]
    county = county.reset_index().rename(columns={"index": "county"})

    total_recent = int(county["outside_recent"].sum())
    total_earlier = int(county["outside_earlier"].sum())
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Domestic wells outside, {label_recent}",
              f"{total_recent:,}")
    c2.metric(
        f"vs {label_earlier}",
        f"{(total_recent - total_earlier) / max(total_earlier, 1):+.0%}",
        help=f"{total_earlier:,} domestic wells outside utility service "
             f"areas in {label_earlier}.",
    )
    top = county.nlargest(1, "change").iloc[0] if not county.empty else None
    if top is not None:
        c3.metric("Fastest-growing county", top["county"],
                  delta=f"{int(top['change']):+,} wells")

    cells = cells[cells["domestic_wells"] >= 2].copy()
    cells["size"] = np.sqrt(cells["domestic_wells"])
    fig = px.scatter_map(
        cells, lat="grid_latitude", lon="grid_longitude",
        color="domestic_wells", size="size", size_max=14,
        color_continuous_scale=SEQUENTIAL,
        range_color=(0, float(cells["domestic_wells"].quantile(.97))),
        custom_data=["grid_latitude", "grid_longitude"],
        hover_data={"domestic_wells": ":,", "size": False,
                    "grid_latitude": False, "grid_longitude": False},
        labels={"domestic_wells": f"New domestic wells, {label_recent}"},
    )
    fig.update_traces(marker=dict(opacity=0.85))
    texas_map_layout(fig)
    fig.update_layout(coloraxis_colorbar=dict(title="Wells", thickness=12))
    st.plotly_chart(
        fig, width="stretch", config=CHART_CONFIG, key="growth_map",
        on_select=_open_site_check_from_map, selection_mode="points",
    )
    st.caption("Each dot is a ~3.5-mile cell. Click one to open the Site "
               "check there.")

    st.markdown(f"**Counties adding the most self-supplied homes "
                f"({label_recent} vs {label_earlier})**")
    st.dataframe(
        county.nlargest(15, "change")[[
            "county", "outside_recent", "outside_earlier", "change",
            "share_outside",
        ]],
        hide_index=True, width="stretch",
        column_config={
            "county": "County",
            "outside_recent": st.column_config.NumberColumn(
                f"Outside utilities {label_recent}", format="%d"),
            "outside_earlier": st.column_config.NumberColumn(
                f"Outside utilities {label_earlier}", format="%d"),
            "change": st.column_config.NumberColumn("Change", format="%+d"),
            "share_outside": st.column_config.NumberColumn(
                "Share of county's domestic wells outside", format="percent"),
        },
    )
    st.caption(
        "Domestic wells from TWDB driller reports (location-flagged reports "
        "excluded). 'Outside' means outside every public water system "
        "service area in the TWDB Water Service Boundary Viewer, which "
        "includes city utilities; boundaries are as reported by the systems "
        "and can lag new development. Complete years only. PUC water CCN "
        "boundaries (Water Utility Regulation Division, Public Utility "
        "Commission of Texas) are also used in the Land check."
    )


# ---------------------------------------------------------
# STATEWIDE: WHAT KIND OF PROPERTY GETS A NEW PRIVATE WELL
# ---------------------------------------------------------

PARCEL_SAMPLE = ROOT / "data/processed/parcels/domestic_well_parcels.csv"
ACRE_BINS = [0, 1, 5, 10, 40, 160, float("inf")]
ACRE_LABELS = ["Under 1 acre", "1–5 acres", "5–10 acres", "10–40 acres",
               "40–160 acres", "Over 160 acres"]


@st.cache_data
def load_parcel_sample():
    if not PARCEL_SAMPLE.exists():
        return pd.DataFrame()
    data = pd.read_csv(PARCEL_SAMPLE, dtype={"report_id": str})
    data["county"] = label_counties(data["county"])
    data["found"] = data["found"].astype(str).eq("True")
    return data


def render_parcel_profile():
    sample = load_parcel_sample()
    if sample.empty:
        return
    found = sample[sample["found"] & sample["acres"].notna()
                   & (sample["acres"] <= 50_000)].copy()
    if len(found) < 200:
        return
    st.subheader("What kind of property gets a new private well?")
    years = f"{int(sample['year'].min())}–{int(sample['year'].max())}"
    found["size"] = pd.cut(found["acres"], ACRE_BINS, labels=ACRE_LABELS,
                           right=False)
    small = (found["acres"] <= EXEMPT_ACRES).mean()
    in_gcd = found["gcd"].notna() if "gcd" in found else None

    c1, c2, c3 = st.columns(3)
    c1.metric("Typical tract", f"{found['acres'].median():,.1f} acres",
              help=f"Median tract size under {len(found):,} sampled "
                   f"domestic wells drilled {years}.")
    c2.metric(f"On {EXEMPT_ACRES} acres or less", f"{small:.0%}",
              help="Wells on tracts this small don't get the automatic "
                   "state permit exemption for home and livestock wells "
                   "(Texas Water Code §36.117); district rules decide.")
    if in_gcd is not None:
        small_in_gcd = ((found["acres"] <= EXEMPT_ACRES) & in_gcd).mean()
        c3.metric("Small tracts inside a district", f"{small_in_gcd:.0%}",
                  help="Share of sampled wells on tracts of 10 acres or less "
                       "that lie inside a groundwater conservation "
                       "district, where the district's permit rules apply.")

    left, right = st.columns(2)
    with left:
        sizes = (found["size"].value_counts(normalize=True)
                 .reindex(ACRE_LABELS).fillna(0).reset_index())
        sizes.columns = ["Tract size", "Share"]
        fig = px.bar(sizes, x="Share", y="Tract size", orientation="h",
                     color_discrete_sequence=[SERIES_COLORS[0]],
                     category_orders={"Tract size": ACRE_LABELS})
        fig.update_traces(hovertemplate="%{y}: %{x:.0%}<extra></extra>")
        fig.update_xaxes(tickformat=".0%")
        fig.update_layout(height=300, margin=dict(t=10, l=0, r=0, b=0))
        show_chart(fig)
    with right:
        owners = (found["owner_type"].value_counts(normalize=True)
                  .reset_index())
        owners.columns = ["Owner type", "Share"]
        fig = px.bar(owners.sort_values("Share"), x="Share", y="Owner type",
                     orientation="h",
                     color_discrete_sequence=[SERIES_COLORS[0]])
        fig.update_traces(hovertemplate="%{y}: %{x:.0%}<extra></extra>")
        fig.update_xaxes(tickformat=".0%")
        fig.update_layout(height=300, margin=dict(t=10, l=0, r=0, b=0))
        show_chart(fig)

    business = (found["owner_type"] == "Business or partnership").mean()
    st.info(
        f"Quick read: half of new private wells go on tracts of "
        f"{found['acres'].median():,.1f} acres or less, and {small:.0%} are "
        f"on {EXEMPT_ACRES} acres or less, too small for the state's "
        "automatic permit exemption, so district rules govern them wherever "
        "a groundwater district exists. "
        f"{business:.0%} sit on land a business or partnership owns today, "
        "such as a builder, developer or ranch entity."
    )
    st.caption(
        f"A random sample of {len(sample):,} domestic wells drilled {years}: "
        f"{int(sample['found'].sum()):,} fell inside a mapped parcel and "
        f"{len(found):,} of those have a usable acreage (TxGIO StratMap Land "
        "Parcels, from county appraisal districts). Current "
        "ownership is shown, which may have changed since drilling. Owner "
        "type is classified from the owner name; names are not stored."
    )


# ---------------------------------------------------------
# STATEWIDE: DROUGHT AND DRILLING
# ---------------------------------------------------------

DROUGHT_PATH = ROOT / "data/processed/drought/county_year_drought_drilling.csv"


@st.cache_data
def load_drought_drilling():
    if not DROUGHT_PATH.exists():
        return pd.DataFrame()
    data = pd.read_csv(DROUGHT_PATH)
    data["county"] = label_counties(data["county"])
    return data


def _strength(r):
    r = abs(r)
    return ("strong" if r >= 0.6 else "moderate" if r >= 0.4
            else "weak" if r >= 0.2 else "no clear")


def render_drought_and_drilling(latest_year, first_year=2001):
    data = load_drought_drilling()
    if data.empty:
        return
    data = data[data["year"].between(first_year, latest_year - 1)]
    yearly = data.groupby("year").agg(
        dsci=("dsci", "mean"),
        domestic=("domestic_wells", "sum"),
        new=("new_supply_wells", "sum"),
        repl=("replacement_or_deepening", "sum"),
        dry=("dry_holes", "sum"),
        supply=("supply_wells", "sum"),
    ).reset_index()
    yearly["repl_per_1k"] = yearly["repl"] / yearly["new"] * 1000
    yearly["dry_rate"] = yearly["dry"] / yearly["supply"]

    st.subheader("Does drought drive drilling?")
    st.write(
        "Statewide drought (U.S. Drought Monitor) alongside three drilling "
        "signals. Each panel has its own scale; read them together by year."
    )
    panels = [
        ("dsci", "Drought index (DSCI, 0–500)", "%{y:.0f}", SERIES_COLORS[1]),
        ("domestic", "New domestic wells", "%{y:,.0f}", SERIES_COLORS[0]),
        ("repl_per_1k", "Replacement + deepening per 1,000 new wells",
         "%{y:.1f}", SERIES_COLORS[0]),
        ("dry_rate", "Dry-hole rate (plugged within 48 h)", "%{y:.1%}",
         SERIES_COLORS[0]),
    ]
    cols = st.columns(2)
    for i, (col, title, fmt, color) in enumerate(panels):
        with cols[i % 2]:
            fig = px.bar(yearly, x="year", y=col,
                         color_discrete_sequence=[color],
                         labels={"year": "", col: ""})
            fig.update_traces(hovertemplate=f"%{{x}}: {fmt}<extra></extra>")
            fig.update_layout(title=dict(text=title, font_size=14),
                              height=240, margin=dict(t=40, l=0, r=0, b=0))
            if col == "dry_rate":
                fig.update_yaxes(tickformat=".1%")
            show_chart(fig)

    changes = yearly.set_index("year").diff()
    r_domestic = changes["domestic"].corr(changes["dsci"])
    r_dry_lag = yearly["dry_rate"].corr(yearly["dsci"].shift(1))
    r_repl = yearly["repl_per_1k"].corr(yearly["dsci"])
    early = yearly[yearly["year"] <= 2007]["repl_per_1k"].mean()
    late = yearly[yearly["year"] >= 2009]["repl_per_1k"].mean()
    recent = yearly[yearly["year"] >= 2016]["repl_per_1k"].mean()
    rose = lambda r: "rose" if r > 0 else "fell"  # noqa: E731
    st.info(
        f"Quick read: in years that got drier, domestic drilling "
        f"{rose(r_domestic)} ({_strength(r_domestic)} link, r = "
        f"{r_domestic:+.2f} on year-to-year changes), and dry holes "
        f"{rose(r_dry_lag)} the following year ({_strength(r_dry_lag)}, "
        f"r = {r_dry_lag:+.2f}). Replacement and deepening wells track "
        f"drought less directly ({_strength(r_repl)}, r = {r_repl:+.2f}): "
        f"about {early:.0f} per 1,000 new wells before 2008, {late:.0f} "
        f"since 2009, and {recent:.0f} since 2016."
    )
    st.caption(
        f"{first_year}–{latest_year - 1}, complete years only; water-supply "
        "wells. Correlations across about two dozen years are descriptive, "
        "not causal. The U.S. Drought Monitor is produced by the National "
        "Drought Mitigation Center (University of Nebraska-Lincoln), USDA "
        "and NOAA."
    )


# ---------------------------------------------------------
# STATEWIDE: OIL AND GAS WATER DEMAND (FracFocus)
# ---------------------------------------------------------

FRAC_DIR = ROOT / "data/processed/frac_water"
ACRE_FOOT_GAL = 325_851
SOURCE_GROUPS = {
    "Groundwater, < 1000TDS": "Fresh groundwater",
    "Groundwater, > 1000TDS": "Brackish groundwater",
    "Produced Water": "Produced water (recycled)",
    "Surface Water, < 1000TDS": "Surface water",
    "Surface Water, > 1000TDS": "Surface water",
    "Other, < 1000TDS": "Other",
    "Other, > 1000TDS": "Other",
}
SOURCE_COLORS = {
    "Fresh groundwater": SERIES_COLORS[0],
    "Brackish groundwater": SERIES_COLORS[2],
    "Produced water (recycled)": SERIES_COLORS[1],
    "Surface water": SERIES_COLORS[4],
    "Other": "#9c9c9c",
}
MIN_SOURCE_COVERAGE = 0.4


@st.cache_data
def load_frac():
    jobs_path = FRAC_DIR / "texas_frac_jobs.csv"
    if not jobs_path.exists():
        return pd.DataFrame(), pd.DataFrame()
    jobs = pd.read_csv(jobs_path, dtype={"api_number": str,
                                         "disclosure_id": str})
    jobs["county"] = label_counties(jobs["county"])
    sources_path = FRAC_DIR / "texas_frac_water_sources.csv"
    sources = (pd.read_csv(sources_path) if sources_path.exists()
               else pd.DataFrame())
    return jobs, sources


def render_frac_water(grid, latest_year, first_year=2014):
    jobs, sources = load_frac()
    if jobs.empty:
        return
    last = latest_year - 1
    jobs = jobs[jobs["year"].between(first_year, last)]
    yearly = jobs.groupby("year").agg(
        jobs=("api_number", "size"),
        acre_ft=("water_gal", lambda s: s.sum() / ACRE_FOOT_GAL),
        median_gal=("water_gal", "median"),
    )
    supply = (
        grid[grid["proposed_use"].isin(["Fracking Supply", "Rig Supply"])
             & grid["year"].between(first_year, last)]
        .groupby("year")["report_count"].sum()
    )
    yearly["supply_wells"] = supply.reindex(yearly.index).fillna(0)
    yearly = yearly.reset_index()

    st.subheader("Oil and gas water demand")
    st.write(
        "How much water Texas frac jobs use (FracFocus disclosures) against "
        "how many new water wells are drilled to supply them (driller "
        "reports marked frac or rig supply)."
    )
    first, final = yearly.iloc[0], yearly.iloc[-1]
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Frac water, {int(final['year'])}",
              f"{final['acre_ft']:,.0f} acre-ft",
              delta=f"{final['acre_ft'] / first['acre_ft'] - 1:+.0%} vs "
                    f"{int(first['year'])}",
              delta_color="off")
    c2.metric("Water per job (median)",
              f"{final['median_gal'] / 1e6:,.1f}M gal",
              delta=f"{final['median_gal'] / first['median_gal']:.1f}× "
                    f"{int(first['year'])}",
              delta_color="off")
    c3.metric("New frac/rig supply wells",
              f"{int(final['supply_wells']):,}",
              delta=f"{final['supply_wells'] / first['supply_wells'] - 1:+.0%}"
                    f" vs {int(first['year'])}",
              delta_color="off")

    left, right = st.columns(2)
    with left:
        fig = px.bar(yearly, x="year", y="acre_ft",
                     color_discrete_sequence=[SERIES_COLORS[1]],
                     labels={"year": "", "acre_ft": ""})
        fig.update_traces(hovertemplate="%{x}: %{y:,.0f} acre-ft"
                                        "<extra></extra>")
        fig.update_layout(title=dict(text="Frac water used (acre-feet)",
                                     font_size=14),
                          height=260, margin=dict(t=40, l=0, r=0, b=0))
        show_chart(fig)
    with right:
        fig = px.bar(yearly, x="year", y="supply_wells",
                     color_discrete_sequence=[SERIES_COLORS[0]],
                     labels={"year": "", "supply_wells": ""})
        fig.update_traces(hovertemplate="%{x}: %{y:,.0f} wells"
                                        "<extra></extra>")
        fig.update_layout(title=dict(text="New frac/rig supply water wells",
                                     font_size=14),
                          height=260, margin=dict(t=40, l=0, r=0, b=0))
        show_chart(fig)

    mix_note = ""
    if not sources.empty:
        all_jobs = jobs.groupby("year").size()
        sources = sources[sources["year"] <= last].copy()
        sources["coverage"] = (sources["jobs_reporting_source"]
                               / sources["year"].map(all_jobs))
        covered = sources[sources["coverage"] >= MIN_SOURCE_COVERAGE].copy()
        if not covered.empty:
            covered["group"] = covered["source"].map(SOURCE_GROUPS).fillna(
                "Other")
            mix = covered.groupby(["year", "group"])["gallons"].sum()
            mix = (mix / mix.groupby(level="year").transform("sum")
                   ).rename("share").reset_index()
            fig = px.bar(mix, x="share", y=mix["year"].astype(int).astype(str),
                         color="group", orientation="h",
                         category_orders={"group": list(SOURCE_COLORS)},
                         color_discrete_map=SOURCE_COLORS,
                         labels={"share": "Share of frac water", "y": "",
                                 "group": "Source"})
            fig.update_traces(hovertemplate="%{y} · %{fullData.name}: "
                                            "%{x:.0%}<extra></extra>",
                              marker_line_width=1)
            fig.update_xaxes(tickformat=".0%")
            fig.update_layout(height=110 + 45 * mix["year"].nunique(),
                              barmode="stack", margin=dict(t=10, l=0, r=0,
                                                           b=0),
                              legend=dict(orientation="h", y=-0.35,
                                          title=None))
            st.markdown("**Where frac water comes from**")
            show_chart(fig)
            produced = mix[mix["group"] == "Produced water (recycled)"]
            fresh = mix[mix["group"] == "Fresh groundwater"]
            if len(produced) >= 2 and len(fresh) >= 2:
                mix_note = (
                    f" Recycled produced water went from "
                    f"{produced['share'].iloc[0]:.0%} to "
                    f"{produced['share'].iloc[-1]:.0%} of frac water "
                    f"({int(produced['year'].iloc[0])}–"
                    f"{int(produced['year'].iloc[-1])}), while fresh "
                    f"groundwater went from {fresh['share'].iloc[0]:.0%} to "
                    f"{fresh['share'].iloc[-1]:.0%}."
                )
            st.caption(
                "Volume-weighted shares from FracFocus water-source "
                "disclosures, shown only for years when at least "
                f"{MIN_SOURCE_COVERAGE:.0%} of Texas jobs reported a source "
                "(source reporting became common in 2024)."
            )

    r = yearly["acre_ft"].corr(yearly["supply_wells"])
    st.info(
        f"Quick read: frac jobs used about {final['acre_ft']:,.0f} acre-feet "
        f"in {int(final['year'])}, {final['acre_ft'] / first['acre_ft']:.1f}× "
        f"{int(first['year'])}, despite fewer jobs, because each job now "
        f"uses {final['median_gal'] / first['median_gal']:.0f}× more water. "
        "Yet "
        f"new frac and rig supply water wells fell "
        f"{1 - final['supply_wells'] / first['supply_wells']:.0%} "
        f"(water use vs new supply wells: r = {r:+.2f}), suggesting demand "
        "is met by fewer, larger sources and by recycled water." + mix_note
    )

    county = (
        jobs[jobs["year"].between(last - 4, last)]
        .groupby("county")["water_gal"].sum().div(ACRE_FOOT_GAL)
        .rename("acre_ft").to_frame()
    )
    county["supply_wells"] = (
        grid[grid["proposed_use"].isin(["Fracking Supply", "Rig Supply"])
             & grid["year"].between(last - 4, last)]
        .groupby("county")["report_count"].sum()
    )
    county = county.fillna(0).nlargest(10, "acre_ft").reset_index()
    st.markdown(f"**Top frac-water counties, {last - 4}–{last}**")
    st.dataframe(
        county, hide_index=True, width="stretch",
        column_config={
            "county": "County",
            "acre_ft": st.column_config.NumberColumn("Frac water (acre-ft)",
                                                     format="%,.0f"),
            "supply_wells": st.column_config.NumberColumn(
                "New frac/rig supply wells", format="%d"),
        },
    )
    st.caption(
        "Frac water: FracFocus Chemical Disclosure Registry (Ground Water "
        "Protection Council and Interstate Oil and Gas Compact Commission), "
        "TotalBaseWaterVolume per job, by job end date. Disclosure is "
        "self-reported by operators. Supply wells: TWDB driller reports. "
        "Complete years only."
    )
