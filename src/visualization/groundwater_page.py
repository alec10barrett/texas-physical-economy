"""Groundwater helpers for the Land check page (site search, nearby wells,
water details) and the statewide water-level trends page.

"If I drill a water well here, what should I expect?" -- answered from what
licensed drillers reported for nearby wells: completed depth, depth to water,
tested yield, the formations they logged, problem water, and who drills here.

Data comes from src/visualization/build_groundwater_profile.py.
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

from wording import period_comparison_note, plural, word

import site_report
import places
import usage
import water_rules
from matching import land_context
from matching.parcel_index import find_parcel, normalize_id, parse_parcel_query
from matching.parcels import parcel_for_address
from matching.service_guard import checked_json
import water_context
from common import (
    CHART_CONFIG,
    CORE_START_YEAR,
    basemap,
    company_name_mapping,
    label_counties,
    map_company_names,
    map_line_color,
    selected_point_lat_lon,
    show_chart,
    texas_map_layout,
)

ROOT = Path(__file__).resolve().parents[2]
GW_PATH = ROOT / "data/processed/groundwater"

EARTH_RADIUS_MI = 3958.8
MIN_WELLS_FOR_ESTIMATE = 10
# Lithology is aggregated to 0.05-degree cells (~3.5 mi); smaller radii
# would often catch no cell centers.
MIN_LITHOLOGY_RADIUS_MI = 3.0

# Categorical slots in fixed order (validated reference palette); gray = Other.
LITHOLOGY_GROUPS = {
    "Sand / gravel": "#257de0",
    "Clay": "#f47230",
    "Shale": "#00b894",
    "Limestone / dolomite": "#f2a600",
    "Sandstone": "#ee7fac",
    "Caliche": "#008a17",
    "Red beds / gypsum": "#6a4ce2",
    "Other / unclassified": "#9c9c9c",
}
CLASS_TO_GROUP = {
    "Sand": "Sand / gravel",
    "Gravel": "Sand / gravel",
    "Sand & gravel": "Sand / gravel",
    "Silt": "Sand / gravel",
    "Clay": "Clay",
    "Shale": "Shale",
    "Limestone / dolomite": "Limestone / dolomite",
    "Sandstone": "Sandstone",
    "Caliche": "Caliche",
    "Red beds": "Red beds / gypsum",
    "Gypsum / anhydrite": "Red beds / gypsum",
}

# Diverging: blue = shallower water, red = deeper, gray midpoint.
DIVERGING = ["#1757ac", "#6aabf1", "#efefef", "#f08a8a", "#c4282a"]
SEQUENTIAL_BLUE = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]

EARLY_PERIOD = (2001, 2010)
RECENT_YEARS = 10
MIN_COUNTY_PERIOD_REPORTS = 20


# ---------------------------------------------------------
# DATA
# ---------------------------------------------------------

def _require(path):
    if not path.exists():
        raise FileNotFoundError(
            f"Groundwater data not found: {path}. "
            "Run src/visualization/build_groundwater_profile.py."
        )
    return path


@st.cache_data(show_spinner="Loading well subsurface data…")
def load_wells():
    wells = pd.read_csv(
        _require(GW_PATH / "well_subsurface.csv"),
        usecols=[
            "report_id", "latitude", "longitude", "grid_latitude",
            "grid_longitude", "county", "year", "proposed_use",
            "location_error", "company_name", "total_depth_ft",
            "static_level_ft", "level_date", "artesian", "yield_gpm",
            "drawdown_ft", "test_type", "injurious_constituents",
            "water_supply_use", "plugged_within_48h",
        ],
        dtype={
            "report_id": str,
            "county": "category",
            "proposed_use": "category",
            "company_name": str,
            "test_type": "category",
            "injurious_constituents": str,
        },
    )
    wells["county"] = label_counties(
        wells["county"].astype("object")
    ).astype("category")
    mapping, _ = company_name_mapping(True)
    wells["company_name"] = map_company_names(wells["company_name"], mapping)
    wells["year"] = wells["year"].astype("Int64")
    for col in ["artesian", "water_supply_use", "plugged_within_48h"]:
        wells[col] = wells[col].astype(str).eq("True")
    wells["location_error"] = (
        pd.to_numeric(wells["location_error"], errors="coerce").fillna(0)
        .astype(int)
    )
    return wells


@st.cache_data(show_spinner="Loading plugging reports…")
def load_plugged():
    plugs = pd.read_csv(_require(GW_PATH / "plugged_wells.csv"),
                        dtype={"plugging_report_id": str,
                               "well_report_id": str})
    plugs["water_supply_use"] = plugs["water_supply_use"].astype(str).eq(
        "True"
    )
    return plugs[plugs["water_supply_use"]]


@st.cache_data
def statewide_dry_hole_rate(wells):
    supply = wells[wells["water_supply_use"]
                   & (wells["year"] >= CORE_START_YEAR)]
    return float(supply["plugged_within_48h"].mean())


@st.cache_data(show_spinner="Loading lithology logs…")
def load_lithology():
    lith = pd.read_csv(_require(GW_PATH / "lithology_grid.csv"))
    lith["group"] = (
        lith["lithology_class"].map(CLASS_TO_GROUP)
        .fillna("Other / unclassified")
    )
    return lith


@st.cache_data
def county_centers(wells):
    return (
        wells[wells["county"] != "Unknown"]
        .groupby("county", observed=True)[["latitude", "longitude"]]
        .median()
        .reset_index()
    )


@st.cache_data
def statewide_grid(wells):
    """0.1-degree density grid used for picking a site."""
    grid = wells.assign(
        cell_lat=(np.floor(wells["latitude"] / 0.1) + 0.5) * 0.1,
        cell_lon=(np.floor(wells["longitude"] / 0.1) + 0.5) * 0.1,
    )
    return (
        grid.groupby(["cell_lat", "cell_lon"])
        .agg(
            wells=("report_id", "size"),
            median_level=("static_level_ft", "median"),
        )
        .reset_index()
        .round({"cell_lat": 3, "cell_lon": 3})
    )


def haversine_mi(lat, lon, lats, lons):
    lat1, lon1 = np.radians(lat), np.radians(lon)
    lat2, lon2 = np.radians(lats), np.radians(lons)
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MI * np.arcsin(np.sqrt(a))


def within_radius(data, lat, lon, radius_mi, lat_col, lon_col):
    """Bounding-box prefilter, then exact great-circle distance."""
    dlat = radius_mi / 69.0
    dlon = radius_mi / (69.0 * max(np.cos(np.radians(lat)), 0.1))
    box = data[
        data[lat_col].between(lat - dlat, lat + dlat)
        & data[lon_col].between(lon - dlon, lon + dlon)
    ].copy()
    box["distance_mi"] = haversine_mi(
        lat, lon, box[lat_col].to_numpy(), box[lon_col].to_numpy()
    )
    return box[box["distance_mi"] <= radius_mi]


def auto_radius(wells, lat, lon, year_range=None):
    """(radius_mi, wells_found): the smallest radius on AUTO_RADIUS_LADDER_MI
    holding at least AUTO_MIN_WELLS water-supply reports in the year range,
    or the largest radius if even that holds fewer. Counts what the water
    answers count (supply wells, location errors excluded)."""
    top = AUTO_RADIUS_LADDER_MI[-1]
    near = within_radius(wells, lat, lon, top, "latitude", "longitude")
    if year_range is not None:
        near = near[near["year"].between(*year_range)]
    if "water_supply_use" in near:
        near = near[near["water_supply_use"].astype(bool)]
    if "location_error" in near and st.session_state.get(
            "exclude_location_error", True):
        near = near[near["location_error"] == 0]
    distances = near["distance_mi"]
    for radius in AUTO_RADIUS_LADDER_MI:
        found = int((distances <= radius).sum())
        if found >= AUTO_MIN_WELLS:
            return radius, found
    return top, int((distances <= top).sum())


def circle(lat, lon, radius_mi, points=72):
    angles = np.linspace(0, 2 * np.pi, points)
    dlat = radius_mi / 69.0 * np.sin(angles)
    dlon = radius_mi / (69.0 * np.cos(np.radians(lat))) * np.cos(angles)
    return lat + dlat, lon + dlon


def fmt_ft(value):
    return "—" if pd.isna(value) else f"{value:,.0f} ft"


# ---------------------------------------------------------
# SITE SELECTION
# ---------------------------------------------------------
# The site lives in st.session_state["gw_lat"/"gw_lon"] (the coordinate
# widgets' keys). Every way of moving it goes through a callback, which
# runs before widgets are drawn and so may change widget values.

DEFAULT_SITE = (32.7, -101.95)  # Lamesa, Southern High Plains
# Wells within this many miles of the site are used for the water answers.
DEFAULT_RADIUS_MI = 5
RADIUS_RANGE_MI = (1, 25)
# Automatic radius: the smallest circle on this ladder that holds at least
# AUTO_MIN_WELLS water-supply reports, so dense areas keep a tight, local
# circle (the old 5 mi default) and sparse ones widen only as far as needed.
# The 10-well floor matches the minimum the water card needs to give an
# answer; 25 mi is the most the manual slider allows.
AUTO_RADIUS_LADDER_MI = (5, 7, 10, 15, 20, 25)
AUTO_MIN_WELLS = 10
TX_BOUNDS = {"lat": (25.0, 37.0), "lon": (-107.0, -93.0)}
CENSUS_GEOCODER = (
    "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
)
LATLON_PATTERN = re.compile(
    r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{2,3}(?:\.\d+)?)\s*$"
)


def _in_texas(lat, lon):
    return (TX_BOUNDS["lat"][0] <= lat <= TX_BOUNDS["lat"][1]
            and TX_BOUNDS["lon"][0] <= lon <= TX_BOUNDS["lon"][1])


def _set_site(lat, lon, label=None, mode="tract", area=None):
    """mode "tract": a specific place (address, coordinates, map click,
    shared link) -> full report. mode "area": a county was picked -> county
    summary only, no parcel answers until the user picks a tract."""
    st.session_state["gw_site_mode"] = mode
    st.session_state["gw_area"] = area if mode == "area" else None
    st.session_state.pop("gw_town", None)
    st.session_state["gw_lat"] = round(float(lat), 4)
    st.session_state["gw_lon"] = round(float(lon), 4)
    # The label is stored with the coordinates it describes, so it can
    # never be shown for a different site.
    st.session_state["gw_site_label"] = (
        (st.session_state["gw_lat"], st.session_state["gw_lon"], label)
        if label else None
    )
    st.session_state.pop("gw_candidate", None)
    # The county box shows only the county that was picked for this site.
    st.session_state["gw_county_jump"] = "—"


def site_label_for(lat, lon):
    """The saved label, only if it was set for these exact coordinates."""
    saved = st.session_state.get("gw_site_label")
    if (isinstance(saved, tuple) and len(saved) == 3
            and abs(saved[0] - lat) < 1e-4 and abs(saved[1] - lon) < 1e-4):
        return saved[2]
    return None


def _init_site():
    ss = st.session_state
    if "gw_site_mode" not in ss:
        # A shared link (or a site kept from another page) is a tract; a
        # shared county link is an area; a fresh visit starts with no site.
        ss["gw_site_mode"] = ("area" if ss.get("gw_area") else
                              "tract" if "gw_lat" in ss else "none")
    st.session_state.setdefault("gw_lat", DEFAULT_SITE[0])
    st.session_state.setdefault("gw_lon", DEFAULT_SITE[1])
    # Clamp URL-seeded values into the widgets' allowed range.
    st.session_state["gw_lat"] = float(np.clip(st.session_state["gw_lat"],
                                               *TX_BOUNDS["lat"]))
    st.session_state["gw_lon"] = float(np.clip(st.session_state["gw_lon"],
                                               *TX_BOUNDS["lon"]))
    try:
        radius = int(st.session_state.get("gw_radius", DEFAULT_RADIUS_MI))
    except (TypeError, ValueError):
        radius = DEFAULT_RADIUS_MI
    if not RADIUS_RANGE_MI[0] <= radius <= RADIUS_RANGE_MI[1]:
        radius = DEFAULT_RADIUS_MI
    st.session_state["gw_radius"] = radius


# Report settings (radius, years, supply-only) are kept in plain session
# keys and copied into their widgets before each run draws them. A widget's
# own state can be dropped by Streamlit (a page it isn't drawn on, an
# interrupted rerun); the plain key can't, so a search or any other rerun
# never silently changes the report's settings.
def _pin_setting(key, default, valid=lambda value: True):
    store = f"_setting_{key}"
    ss = st.session_state
    if store not in ss or not valid(ss[store]):
        current = ss.get(key, default)
        ss[store] = current if valid(current) else default
    ss[key] = ss[store]


def _save_setting(key):
    st.session_state[f"_setting_{key}"] = st.session_state[key]


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def geocode_address(address):
    """US Census Bureau geocoder (public, no key). Returns (lat, lon, match)
    or None."""
    response = requests.get(
        CENSUS_GEOCODER,
        params={"address": address, "benchmark": "Public_AR_Current",
                "format": "json"},
        timeout=10,
    )
    response.raise_for_status()
    # An error body, a maintenance page or a reply with no "result" raises
    # (the search then says the service didn't respond), never "no match".
    data = checked_json(response, ("result",))
    matches = (data.get("result") or {}).get("addressMatches", [])
    if not matches:
        return None
    best = matches[0]
    return (best["coordinates"]["y"], best["coordinates"]["x"],
            best.get("matchedAddress", address))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _txdot_city(name):
    return land_context.city_center(name)


def lookup_city(name):
    """Center of a Texas town or community, or None. First the Census
    Gazetteer list built locally (cities, towns and unincorporated
    communities such as Driftwood; no network), then TxDOT City
    Boundaries, the layer the city-limits check already uses."""
    found = places.find_place(name)
    if found:
        return found
    return _txdot_city(name)


def town_county(lat, lon, centers):
    """The county a town's center is in: the Census geocoder, else the
    county whose well center is nearest (a guess, fine for opening that
    county's view). None when neither works."""
    try:
        geos = land_context._census_geographies(lat, lon, 8, retries=0)
        name = geos["Counties"][0].get("BASENAME")
        if name and (centers["county"] == name).any():
            return name
    except Exception:  # noqa: BLE001 - fall back to the nearest center
        pass
    if centers.empty:
        return None
    dist = ((centers["latitude"] - lat) ** 2
            + ((centers["longitude"] - lon)
               * np.cos(np.radians(lat))) ** 2)
    return str(centers.loc[dist.idxmin(), "county"])


def _on_search(centers):
    query = (st.session_state.get("gw_search") or "").strip()
    st.session_state["gw_search_error"] = None
    if not query:
        return
    # 0. "parcel <id> <county>" (local parcel-ID index)
    parcel_query = parse_parcel_query(query)
    if parcel_query:
        county, parcel_id = parcel_query
        try:
            found = find_parcel(county, parcel_id)
        except LookupError:
            st.session_state["gw_search_error"] = (
                f"Parcel-ID search isn't available for {county} County yet. "
                "Search the site address or coordinates instead.")
            usage.log("search", county=county, kind="parcel_id", ok=False,
                      reason="no index")
            return
        if not found:
            st.session_state["gw_search_error"] = (
                f"Parcel {parcel_id} wasn't found in {county} County's "
                "appraisal records.")
            usage.log("search", county=county, kind="parcel_id", ok=False,
                      reason="not found")
            return
        _set_site(found[0], found[1],
                  f"Parcel {normalize_id(parcel_id)}, {county} County")
        usage.log("search", county=county, kind="parcel_id", ok=True)
        return
    # 1. "lat, lon"
    match = LATLON_PATTERN.match(query)
    if match:
        lat, lon = float(match.group(1)), float(match.group(2))
        if _in_texas(lat, lon):
            _set_site(lat, lon, f"{lat:.4f}, {lon:.4f}")
            usage.log("search", kind="coordinates", ok=True)
        else:
            usage.log("search", kind="coordinates", ok=False,
                      reason="outside Texas")
            st.session_state["gw_search_error"] = (
                "Those coordinates are outside Texas."
            )
        return
    # 2. county name ("Hays", "Hays County", "Hays County, TX")
    name = re.sub(r"\s+county$", "",
                  land_context.PLACE_SUFFIX.sub("", query).strip(" ,"),
                  flags=re.IGNORECASE)
    hit = centers[centers["county"].str.lower() == name.lower()]
    if not hit.empty:
        row = hit.iloc[0]
        _set_site(row["latitude"], row["longitude"],
                  f"{row['county']} County", mode="area",
                  area=row["county"])
        usage.log("search", county=row["county"], kind="county", ok=True)
        return
    # 3. city or town name ("Dripping Springs", "near Dripping Springs, TX")
    place = land_context.place_name(query)
    if place:
        try:
            city = lookup_city(place)
        except (requests.RequestException, ValueError, KeyError):
            city = None  # fall through to the address search
        if city and _in_texas(city["lat"], city["lon"]):
            # A town is a place, not a tract: checking its center would
            # run a full report on whatever parcel sits there. Open the
            # county view centered on the town and ask for the tract.
            county = town_county(city["lat"], city["lon"], centers)
            if county:
                _set_site(city["lat"], city["lon"], f"{city['name']}, TX",
                          mode="area", area=county)
                st.session_state["gw_town"] = {
                    "name": city["name"], "lat": float(city["lat"]),
                    "lon": float(city["lon"])}
                usage.log("search", kind="city", ok=True)
                return
            _set_site(city["lat"], city["lon"],
                      f"Center of {city['name']}, TX")
            usage.log("search", kind="city", ok=True)
            return
    # 4. street address
    if not re.search(r"\b(tx|texas)\b", query, flags=re.IGNORECASE):
        query += ", TX"
    try:
        result = geocode_address(query)
    except (requests.RequestException, ValueError):
        st.session_state["gw_search_error"] = (
            "The address service didn't respond. Try again, or enter "
            "coordinates."
        )
        usage.log("search", kind="address", ok=False,
                  reason="geocoder unavailable")
        return
    if result is None or not _in_texas(result[0], result[1]):
        st.session_state["gw_search_error"] = (
            "No Texas match. Try a full street address with city, a city or "
            "town name, a county name, or \"lat, lon\" from a map app."
        )
        usage.log("search", kind="address", ok=False, reason="no match")
        return
    # Street geocoders put the point on the road; move it inside the parcel
    # whose site address matches, so every tract check uses that lot.
    lat, lon = result[0], result[1]
    try:
        inside = parcel_for_address(lat, lon, result[2], timeout=15)
    except requests.RequestException:
        inside = None
    if inside:
        lat, lon = inside
    usage.log("search", kind="address", ok=True,
              parcel_matched_by_address=bool(inside))
    _set_site(lat, lon, result[2].title().replace(", Tx,", ", TX"))


def _on_county_jump(centers):
    choice = st.session_state.get("gw_county_jump")
    if not choice or choice == "—":
        return
    row = centers[centers["county"] == choice].iloc[0]
    _set_site(row["latitude"], row["longitude"], f"{choice} County",
              mode="area", area=choice)
    st.session_state["gw_county_jump"] = choice


def _on_map_select(key):
    """Map clicks propose a point; 'Use this point' confirms it."""
    event = st.session_state.get(key)
    try:
        points = event["selection"]["points"]
    except (KeyError, TypeError):
        return
    if not points:
        return
    point = points[0]
    lat, lon = selected_point_lat_lon(point)
    if lat is None or lon is None:
        return
    label = point.get("hovertext") or point.get("text")
    st.session_state["gw_candidate"] = (lat, lon, label)


def _on_use_candidate():
    # A second click, or a button left over from an earlier run, can fire
    # after the point was used (and cleared): nothing to do then.
    candidate = st.session_state.get("gw_candidate")
    if not candidate:
        return
    lat, lon, label = candidate
    _set_site(lat, lon, label if isinstance(label, str) and len(label) < 60
              else None)
    st.session_state["nav_page"] = "Land check"


def _on_cancel_candidate():
    st.session_state.pop("gw_candidate", None)


def _on_coordinates_changed():
    st.session_state["gw_site_label"] = None
    st.session_state["gw_site_mode"] = "tract"
    st.session_state["gw_county_jump"] = "—"


def render_candidate_prompt(key_suffix):
    candidate = st.session_state.get("gw_candidate")
    if not candidate:
        return
    lat, lon, _ = candidate
    with st.container(border=True):
        text, use, cancel = st.columns([4, 1.4, 1])
        text.markdown(f"📍 **Selected point:** {lat:.4f}, {lon:.4f}")
        use.button("Use this point", type="primary",
                   on_click=_on_use_candidate, key=f"gw_use_{key_suffix}",
                   width="stretch")
        cancel.button("Cancel", on_click=_on_cancel_candidate,
                      key=f"gw_cancel_{key_suffix}", width="stretch")


def render_area_map(points, center, town=None):
    """County mode: the county's water wells as clickable dots; a click
    proposes that spot, "Use this point" opens the tract report."""
    fig = go.Figure(go.Scattermap(
        lat=points["latitude"], lon=points["longitude"], mode="markers",
        marker=dict(size=9, color="#0e6fd8", opacity=0.6),
        hovertemplate="Click to check a tract near here<extra></extra>",
    ))
    fig.update_layout(map=dict(style=basemap("open-street-map"),
                               center=dict(lat=center[0], lon=center[1]),
                               zoom=8.5),
                      height=420, margin=dict(r=0, t=0, l=0, b=0),
                      showlegend=False)
    if town:
        fig.add_trace(go.Scattermap(
            lat=[town["lat"]], lon=[town["lon"]], mode="markers+text",
            text=[town["name"]], textposition="top right",
            marker=dict(size=14, color="#d9480f"), hoverinfo="skip",
            showlegend=False))
        fig.update_layout(map=dict(
            style=basemap("open-street-map"),
            center=dict(lat=town["lat"], lon=town["lon"]), zoom=11))
    _clickable_chart(fig, "gw_area_map")
    st.caption("Dots are water wells drillers reported in the county. Click "
               "the one nearest your land, or search its address above.")


def _clickable_chart(fig, key):
    st.plotly_chart(
        fig,
        width="stretch",
        config=CHART_CONFIG,
        on_select=lambda: _on_map_select(key),
        selection_mode="points",
        key=key,
    )


# ---------------------------------------------------------
# PAGE
# ---------------------------------------------------------

def load_or_stop():
    try:
        return load_wells(), load_lithology()
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()


def render_trends_page():
    """Statewide water-level trends (research view)."""
    st.markdown("### Water-level trends · Where is groundwater dropping?")
    wells, _ = load_or_stop()
    _init_site()
    render_candidate_prompt("trend")
    render_statewide_trends(wells)


def render_search_box(wells):
    """Main-area site search: address, town, county, coordinates."""
    centers = county_centers(wells)
    search_col, county_col = st.columns([3, 2])
    search_col.text_input(
        "Address, town, county, or coordinates",
        key="gw_search",
        placeholder="Address, town, county or 30.05, -99.14",
        on_change=_on_search,
        args=(centers,),
        help="A town name opens that town's county so you can pick your "
             "tract on the map; for land outside town, click the map or "
             "paste the tract's coordinates from a map app. Town names are looked up in TxDOT's city list and "
             "street addresses with the US Census Bureau geocoder, which "
             "receive the text you enter. Parcel IDs work too, e.g. "
             "\"parcel 849736 Anderson\".",
    )
    county_col.selectbox(
        "Or start from a county",
        options=["—"] + centers["county"].astype(str).tolist(),
        key="gw_county_jump",
        on_change=_on_county_jump,
        args=(centers,),
        help="Moves the site to the middle of the county's reported wells.",
    )
    if st.session_state.get("gw_search_error"):
        message = st.session_state["gw_search_error"]
        if st.session_state.get("gw_site_mode") in ("tract", "area"):
            message += " The site below hasn't changed."
        st.error(message)


def radius_setting():
    """The well search radius slider, in the sidebar. Land check and Batch
    & compare share it (session key gw_radius). Returns the radius in mi."""
    _pin_setting("gw_radius", DEFAULT_RADIUS_MI,
                 lambda v: isinstance(v, int)
                 and RADIUS_RANGE_MI[0] <= v <= RADIUS_RANGE_MI[1])
    radius = st.sidebar.slider(
        "Well search radius (miles)", *RADIUS_RANGE_MI, key="gw_radius",
        on_change=_save_setting, args=("gw_radius",),
        help="The water answers use driller reports for wells within this "
             "distance of the site: well depth, yield, dry holes and water "
             "quality. A wider circle finds more wells but includes ones "
             f"farther from your land. Default {DEFAULT_RADIUS_MI} miles.")
    st.sidebar.caption(
        "Changes the water answers and the verdict"
        + (f" (default {DEFAULT_RADIUS_MI} mi)." if radius != DEFAULT_RADIUS_MI
           else "."))
    return radius


def site_settings(wells, container=None):
    """Controls for the exact point and the well search, in the sidebar's
    collapsed "Advanced" section when one is passed. The search radius is
    picked automatically from how many wells are nearby (auto_radius), so
    the verdict doesn't move when someone drags a slider; a checkbox here
    lets an expert set it by hand. Returns (lat, lon, radius, year_range,
    supply_only)."""
    box = container or st.sidebar.expander("Advanced")
    max_year = int(wells["year"].max())
    st.session_state["gw_years_default"] = (CORE_START_YEAR, max_year)
    box.markdown("**Exact coordinates**")
    lat = box.number_input(
        "Latitude", min_value=TX_BOUNDS["lat"][0],
        max_value=TX_BOUNDS["lat"][1], step=0.01, format="%.4f",
        key="gw_lat", on_change=_on_coordinates_changed,
    )
    lon = box.number_input(
        "Longitude", min_value=TX_BOUNDS["lon"][0],
        max_value=TX_BOUNDS["lon"][1], step=0.01, format="%.4f",
        key="gw_lon", on_change=_on_coordinates_changed,
    )
    box.markdown("**Nearby-well search**")
    _pin_setting("gw_years", (CORE_START_YEAR, max_year),
                 lambda v: (isinstance(v, (tuple, list)) and len(v) == 2
                            and CORE_START_YEAR <= v[0] <= v[1] <= max_year))
    year_range = box.slider(
        "Report year", CORE_START_YEAR, max_year, key="gw_years",
        on_change=_save_setting, args=("gw_years",),
        help="TWDB's Submitted Drillers Reports begin in February 2001.",
    )
    _pin_setting("gw_supply_only", True, lambda v: isinstance(v, bool))
    supply_only = box.checkbox(
        "Water-supply wells only", key="gw_supply_only",
        on_change=_save_setting, args=("gw_supply_only",),
        help="Domestic, irrigation, stock, public supply, and industrial "
             "wells. Monitoring wells and soil borings are usually shallow "
             "and would skew depth and water-level figures.",
    )
    _pin_setting("gw_radius_manual", False, lambda v: isinstance(v, bool))
    manual = box.checkbox(
        "Set the well search radius myself", key="gw_radius_manual",
        on_change=_save_setting, args=("gw_radius_manual",),
        help="By default the radius is the smallest circle (from "
             f"{AUTO_RADIUS_LADDER_MI[0]} up to {AUTO_RADIUS_LADDER_MI[-1]} "
             f"miles) holding at least {AUTO_MIN_WELLS} nearby water wells. "
             "A manual radius can change the water answers and the verdict.")
    if manual:
        _pin_setting("gw_radius", DEFAULT_RADIUS_MI,
                     lambda v: isinstance(v, int)
                     and RADIUS_RANGE_MI[0] <= v <= RADIUS_RANGE_MI[1])
        radius = box.slider(
            "Well search radius (miles)", *RADIUS_RANGE_MI, key="gw_radius",
            on_change=_save_setting, args=("gw_radius",))
    else:
        radius, _ = auto_radius(wells, lat, lon, year_range)
    return lat, lon, radius, year_range, supply_only


def nearby(wells, lat, lon, radius, year_range, supply_only):
    """Nearby reports and the dry-hole figures. Returns a dict."""
    near = within_radius(wells, lat, lon, radius, "latitude", "longitude")
    near = near[near["year"].between(*year_range)]
    if supply_only:
        near = near[near["water_supply_use"]]
    if st.session_state.get("exclude_location_error", True):
        near = near[near["location_error"] == 0]
    county = (near["county"].astype(str).value_counts().index[0]
              if not near.empty else None)
    supply_near = near[near["water_supply_use"]]
    return {
        "near": near, "supply_near": supply_near,
        "county": county if county != "Unknown" else None,
        "dry_rate": (float(supply_near["plugged_within_48h"].mean())
                     if len(supply_near) >= MIN_WELLS_FOR_ESTIMATE else None),
        "state_dry_rate": statewide_dry_hole_rate(wells),
    }


def _matched_aquifers(facts):
    return ((facts or {}).get("aquifer_match") or {}).get("aquifers") or None


def render_aquifer_note(facts):
    match = (facts or {}).get("aquifer_match")
    if not match:
        return
    if match["aquifers"]:
        lo, hi = match["window"]
        st.caption(
            f"Aquifer: local driller wells most likely tap the "
            f"{', '.join(match['aquifers'])}, judged from "
            f"{plural(match['matched_wells'], 'state-recorded well')} within "
            f"{match['search_mi']:g} mi drilled to similar depths "
            f"({lo:,.0f}–{hi:,.0f} ft). Driller reports don't record the "
            "aquifer, so this is an estimate. Lab samples and monitored "
            "levels below use this aquifer.")
    else:
        st.caption("Aquifer: we couldn't tell which aquifer local wells "
                   "tap (too few state-recorded wells at similar depths), "
                   "so lab samples and monitored levels below may come "
                   "from a different one.")


def render_water_details(wells, lith, N, facts, lat, lon, radius,
                         year_range):
    """Everything about water at the site: wells, geology, cost, quality,
    levels."""
    near, supply_near = N["near"], N["supply_near"]
    dry_rate, state_dry_rate = N["dry_rate"], N["state_dry_rate"]
    st.markdown(f"##### Driller reports within {radius} mi")
    render_site_map(wells, near, lat, lon, radius)
    if len(near) < MIN_WELLS_FOR_ESTIMATE:
        st.warning(
            f"Only {plural(len(near), 'matching well report')} nearby. Widen the "
            "well search radius in the sidebar. "
            "Typical values are not shown for fewer than "
            f"{MIN_WELLS_FOR_ESTIMATE} reports."
        )
        if near.empty:
            return

    enough = len(near) >= MIN_WELLS_FOR_ESTIMATE
    levels = near.loc[~near["artesian"], "static_level_ft"].dropna()
    depths = near["total_depth_ft"].dropna()
    yields = near["yield_gpm"].dropna()
    # A wrapping row of content-width stats: on narrow screens they move
    # to a new line instead of cutting off their labels and values.
    stats = st.container(horizontal=True, gap="medium")
    stats.metric("Reports", f"{len(near):,}", width="content")
    stats.metric(
        "Well depth",
        fmt_ft(depths.median()) if enough else "—",
        width="content",
        help="Typical (median) depth drillers reported. "
             f"Middle half: {fmt_ft(depths.quantile(.25))}–"
             f"{fmt_ft(depths.quantile(.75))} "
             f"({plural(len(depths), 'report')}).",
    )
    stats.metric(
        "Depth to water",
        fmt_ft(levels.median()) if enough and len(levels) else "—",
        width="content",
        help="Typical (median) water level below the ground when the well "
             "was finished. Flowing (artesian) wells excluded. "
             f"Middle half: {fmt_ft(levels.quantile(.25))}–"
             f"{fmt_ft(levels.quantile(.75))} "
             f"({plural(len(levels), 'report')}).",
    )
    stats.metric(
        "Yield",
        f"{yields.median():,.0f} gpm" if enough and len(yields) else "—",
        width="content",
        help="Typical gallons per minute reported per well. A home needs "
             "roughly 5–10 gpm. Most tests are short estimates, not pump "
             f"tests ({plural(len(yields), 'report')}).",
    )
    dry_k = int(supply_near["plugged_within_48h"].sum())
    dry_n = len(supply_near)
    small = water_rules.is_small(dry_n)
    interval = water_rules.wilson_interval(dry_k, dry_n)
    stats.metric(
        "Dry holes",
        (f"{dry_k} of {dry_n}" if small else f"{dry_rate:.1%}")
        if dry_rate is not None else "—",
        delta=(
            "limited data" if small else
            f"{(dry_rate - state_dry_rate) * 100:+.1f} pts vs Texas"
        ) if dry_rate is not None else None,
        delta_color="off" if small else "inverse",
        width="content",
        help="Share of nearby water wells the driller plugged within 48 "
             "hours of drilling, which usually means a dry or unusable "
             f"hole. Statewide: {state_dry_rate:.1%}."
             + (f" 90% range for this area: {interval[0]:.0%}–"
                f"{interval[1]:.0%} (Wilson interval on {dry_k} of {dry_n})."
                if interval else ""),
    )
    site_report.render_percentiles(facts)
    render_aquifer_note(facts)
    note = water_rules.small_sample_note(len(near))
    if note:
        st.caption(note)

    st.divider()
    left, right = st.columns([3, 2])
    with left:
        render_lithology(lith, lat, lon, radius)
    with right:
        render_depth_distribution(near)

    st.divider()
    render_risk_and_cost(supply_near, facts, dry_rate, state_dry_rate,
                         lat, lon, radius, year_range)

    st.divider()
    if water_context.available():
        water_context.render_water_quality(
            lat, lon, radius, near["injurious_constituents"].dropna(),
            aquifers=_matched_aquifers(facts),
        )
    else:
        render_problem_water(near)

    st.divider()
    if water_context.available():
        water_context.render_monitored_levels(
            lat, lon, radius, aquifers=_matched_aquifers(facts))
        st.divider()
    render_local_level_trend(near, year_range, facts)


def render_drillers_and_data(N, lat, lon, radius, year_range):
    near = N["near"]
    render_local_drillers(near, year_range)
    st.divider()
    if near.empty:
        return
    export = near.sort_values("distance_mi")[[
        "report_id", "distance_mi", "year", "county", "proposed_use",
        "total_depth_ft", "static_level_ft", "level_date", "artesian",
        "yield_gpm", "drawdown_ft", "test_type", "injurious_constituents",
        "company_name",
    ]].round({"distance_mi": 2})
    st.download_button(
        "Download nearby well reports (CSV)",
        data=export.to_csv(index=False).encode("utf-8"),
        file_name=f"nearby_wells_{lat:.3f}_{lon:.3f}_{radius}mi.csv",
        mime="text/csv",
        width="stretch",
    )
    st.caption(
        "The export omits well coordinates and owner details. Look up a "
        "full report on the TWDB Water Data Interactive viewer by its "
        "report ID."
    )
    render_site_notes()


def render_site_map(wells, near, lat, lon, radius):
    fig = go.Figure()
    shown = near.dropna(subset=["static_level_ft"])
    if not shown.empty:
        shown = shown.assign(
            hover=(
                "Depth to water: " + shown["static_level_ft"].map("{:,.0f} ft".format)
                + "<br>Well depth: " + shown["total_depth_ft"].map(
                    lambda v: "—" if pd.isna(v) else f"{v:,.0f} ft")
                + "<br>" + shown["proposed_use"].astype(str)
                + " · " + shown["year"].astype(str)
            )
        )
        fig.add_trace(go.Scattermap(
            lat=shown["latitude"], lon=shown["longitude"],
            mode="markers",
            marker=dict(
                size=9,
                color=shown["static_level_ft"],
                colorscale=[[i / 4, c] for i, c in enumerate(SEQUENTIAL_BLUE)],
                cmin=0,
                cmax=float(shown["static_level_ft"].quantile(.95)) or 1,
                colorbar=dict(title="Depth to<br>water (ft)", thickness=12),
            ),
            customdata=np.c_[shown["latitude"], shown["longitude"]],
            text=shown["hover"],
            hovertemplate="%{text}<extra></extra>",
            name="Reported wells",
        ))
    others = near[near["static_level_ft"].isna()]
    if not others.empty:
        fig.add_trace(go.Scattermap(
            lat=others["latitude"], lon=others["longitude"],
            mode="markers",
            marker=dict(size=6, color="#9c9c9c"),
            customdata=np.c_[others["latitude"], others["longitude"]],
            hovertemplate="No water level reported<extra></extra>",
            name="No water level",
        ))
    ring_lat, ring_lon = circle(lat, lon, radius)
    fig.add_trace(go.Scattermap(
        lat=ring_lat, lon=ring_lon, mode="lines",
        line=dict(width=2, color=map_line_color("#0e3d7e")),
        hoverinfo="skip", name=f"{radius} mi radius",
    ))
    fig.add_trace(go.Scattermap(
        lat=[lat], lon=[lon], mode="markers",
        marker=dict(size=14, color="#ec4647"),
        hovertemplate="Current site<extra></extra>", name="Site",
    ))
    candidate = st.session_state.get("gw_candidate")
    if candidate:
        fig.add_trace(go.Scattermap(
            lat=[candidate[0]], lon=[candidate[1]], mode="markers",
            marker=dict(size=16, color="#f47230"),
            hovertemplate="Selected point: use it from the bar above"
                          "<extra></extra>",
            name="Selected point",
        ))
    zoom = float(np.clip(11.2 - np.log2(max(radius, 1)) * 1.0, 6, 13))
    fig.update_layout(
        map=dict(style=basemap(), center=dict(lat=lat, lon=lon),
                 zoom=zoom),
        height=480,
        margin=dict(r=0, t=0, l=0, b=0),
        showlegend=False,
    )
    _clickable_chart(fig, "gw_site_map")
    st.caption("Click a well to select it as a new site.")

    with st.expander("Pick a different spot on the statewide map"):
        grid = statewide_grid(wells)
        state = px.scatter_map(
            grid, lat="cell_lat", lon="cell_lon",
            color="wells", color_continuous_scale=SEQUENTIAL_BLUE,
            range_color=(0, float(grid["wells"].quantile(.95))),
            custom_data=["cell_lat", "cell_lon"],
            hover_data={"wells": ":,", "median_level": ":,.0f",
                        "cell_lat": False, "cell_lon": False},
            labels={"wells": "Well reports",
                    "median_level": "Median depth to water (ft)"},
        )
        state.update_traces(marker=dict(size=6))
        texas_map_layout(state)
        _clickable_chart(state, "gw_state_map")
        st.caption("Each dot is a ~7-mile cell. Click one, then choose "
                   "\"Use this point\".")


def render_regulation_safe(lat, lon):
    in_gcd = water_context.render_regulation(lat, lon)
    st.divider()
    water_context.render_parcel(lat, lon, in_gcd)


def render_risk_and_cost(supply_near, facts, dry_rate, state_dry_rate,
                         lat, lon, radius, year_range):
    st.subheader("Will a well here work out, and what might it cost?")
    dry_col, retire_col, cost_col = st.columns(3)

    with dry_col:
        st.markdown("**Dry holes**")
        if dry_rate is None:
            st.caption("Too few nearby water-supply wells to estimate.")
        else:
            dry_n = int(supply_near["plugged_within_48h"].sum())
            st.markdown(
                f"{dry_n:,} of {plural(len(supply_near), 'water-supply well')} "
                f"(**{dry_rate:.1%}**) {word(dry_n, 'was', 'were')} plugged "
                "within 48 hours of "
                f"drilling ({supply_near['year'].min():.0f}–"
                f"{supply_near['year'].max():.0f}). Texas overall: "
                f"{state_dry_rate:.1%}."
            )
            by_year = (
                supply_near.groupby("year")["plugged_within_48h"]
                .agg(["mean", "size"]).reset_index()
            )
            by_year = by_year[by_year["size"] >= 10]
            if len(by_year) >= 5:
                fig = px.bar(by_year, x="year", y="mean",
                             color_discrete_sequence=["#f47230"],
                             custom_data=["size"],
                             labels={"year": "", "mean": "Dry-hole rate"})
                fig.update_traces(
                    hovertemplate="%{x}: %{y:.1%} of %{customdata[0]} wells"
                                  "<extra></extra>")
                fig.add_hline(y=state_dry_rate, line_dash="dash",
                              line_color="#9c9c9c",
                              annotation_text="Texas",
                              annotation_position="top left")
                fig.update_layout(height=220, margin=dict(t=10, l=0, r=0,
                                                          b=0))
                fig.update_yaxes(tickformat=".0%")
                show_chart(fig)
        st.caption(
            "Proxy: the driller's \"plugged within 48 hours\" flag. It also "
            "catches holes abandoned for bad water or drilling problems."
        )

    with retire_col:
        st.markdown("**Wells taken out of service**")
        plugs = within_radius(load_plugged(), lat, lon, radius,
                              "latitude", "longitude")
        plugs = plugs[plugs["plugging_year"].between(*year_range)]
        if plugs.empty:
            st.caption("No plugging reports for water-supply wells nearby.")
        else:
            ages = plugs["age_at_plugging_years"].dropna()
            # Holes plugged in their first year were never really in
            # service; report them apart from retirements.
            early = int((ages < 1).sum())
            service_ages = ages[ages >= 1]
            ratio = len(plugs) / max(len(supply_near), 1)
            text = (
                f"**{len(plugs):,}** water-supply "
                f"{word(len(plugs), 'well was', 'wells were')} plugged nearby "
                f"in {year_range[0]}–{year_range[1]}, about "
                f"**{ratio:.2f}** for every new water-supply well."
            )
            if len(service_ages) >= 5:
                text += (
                    f" Wells retired after at least a year of service were "
                    f"typically **{service_ages.median():.0f} years** old "
                    f"({len(service_ages):,} with a known drill date)."
                )
            if early:
                text += (f" {plural(early, 'was', 'were')} plugged within "
                         "its first year." if early == 1 else
                         f" {plural(early, 'was', 'were')} plugged within "
                         "their first year.")
            st.markdown(text)
        st.caption(
            "From TWDB plugging reports. Wells are plugged for many reasons "
            "(going dry, failing casing, replaced, property redeveloped); "
            "the report does not record which."
        )

    with cost_col:
        site_report.render_cost(facts)


def render_lithology(lith, lat, lon, radius):
    st.subheader("What drillers logged at each depth")
    search = max(radius, MIN_LITHOLOGY_RADIUS_MI)
    cells = within_radius(lith, lat, lon, search, "grid_latitude",
                          "grid_longitude")
    if cells.empty:
        st.info("No lithology logs near this site.")
        return

    band = (
        cells.groupby(["band_order", "depth_band", "group"], as_index=False)
        ["feet"].sum()
    )
    band["share"] = band["feet"] / band.groupby("band_order")["feet"].transform("sum")
    band_reports = (
        cells.groupby(["band_order", "depth_band"])["reports"].max()
    )
    # Hide sparsely logged deep bands so a single deep well isn't a "profile".
    keep = band_reports[band_reports >= 3].index.get_level_values("band_order")
    band = band[band["band_order"].isin(keep)]
    if band.empty:
        st.info("Too few lithology logs near this site.")
        return
    order = (
        band.sort_values("band_order")["depth_band"].drop_duplicates().tolist()
    )

    fig = px.bar(
        band, x="share", y="depth_band", color="group", orientation="h",
        category_orders={"depth_band": order,
                         "group": list(LITHOLOGY_GROUPS)},
        color_discrete_map=LITHOLOGY_GROUPS,
        custom_data=["feet"],
        labels={"share": "Share of logged footage", "depth_band": "",
                "group": "Material"},
    )
    fig.update_traces(
        marker_line_width=1,
        hovertemplate="%{y}<br>%{fullData.name}: %{x:.0%}"
                      "<br>%{customdata[0]:,.0f} ft logged<extra></extra>",
    )
    fig.update_layout(
        xaxis_tickformat=".0%", barmode="stack", height=380,
        bargap=0.25, margin=dict(t=10, l=0, r=0, b=0),
        legend=dict(orientation="h", y=-0.18, title=None),
    )
    show_chart(fig)
    note = (
        f"From driller lithology logs in ~3.5-mile cells within {search:g} mi."
        " Driller descriptions are free text, grouped by keyword; "
        "deep bands with fewer than 3 logged wells are hidden."
    )
    if search > radius:
        note += f" Search widened from {radius} mi to cover at least one cell."
    st.caption(note)


def render_depth_distribution(near):
    st.subheader("How deep do wells go here?")
    depths = near["total_depth_ft"].dropna()
    if len(depths) < MIN_WELLS_FOR_ESTIMATE:
        st.info("Too few depth reports to chart.")
        return
    cap = depths.quantile(.99)
    fig = px.histogram(
        depths[depths <= cap], nbins=30,
        labels={"value": "Completed well depth (ft)"},
        color_discrete_sequence=["#257de0"],
    )
    fig.add_vline(x=depths.median(), line_dash="dash", line_color="#0e3d7e",
                  annotation_text=f"median {depths.median():,.0f} ft",
                  annotation_position="top right")
    fig.update_traces(marker_line_width=1, marker_line_color="white",
                      hovertemplate="%{x} ft<br>%{y:,} wells<extra></extra>")
    fig.update_layout(showlegend=False, height=380, bargap=0.05,
                      yaxis_title="Well reports",
                      margin=dict(t=10, l=0, r=0, b=0))
    show_chart(fig)
    st.caption("Deepest 1% of reports trimmed from the chart only.")


def render_local_level_trend(near, year_range, facts=None):
    st.subheader("Depth to water in newly drilled wells")
    data = near[~near["artesian"]].dropna(subset=["static_level_ft", "year"])
    if len(data) < MIN_WELLS_FOR_ESTIMATE:
        st.info("Too few water-level reports to chart a trend.")
        return
    data = data.assign(year=data["year"].astype(int))
    annual = (
        data.groupby("year")["static_level_ft"]
        .agg(["median", "size"]).reset_index()
    )
    annual_ok = annual[annual["size"] >= 3]

    fig = go.Figure()
    jitter = np.random.default_rng(0).uniform(-0.3, 0.3, len(data))
    fig.add_trace(go.Scatter(
        x=data["year"] + jitter, y=data["static_level_ft"], mode="markers",
        marker=dict(size=8, color="#84b9f3", opacity=0.55,
                    line=dict(width=1, color="white")),
        name="Individual well",
        customdata=data[["proposed_use", "total_depth_ft"]].astype(str),
        hovertemplate="%{y:,.0f} ft to water<br>%{customdata[0]}"
                      "<extra>Individual well</extra>",
    ))
    fig.add_trace(go.Scatter(
        x=annual_ok["year"], y=annual_ok["median"], mode="lines+markers",
        line=dict(width=2, color="#0e3d7e"), marker=dict(size=8),
        name="Annual median",
        customdata=annual_ok["size"],
        hovertemplate="%{x}: median %{y:,.0f} ft (%{customdata} wells)"
                      "<extra></extra>",
    ))
    fig.update_layout(
        yaxis=dict(autorange="reversed", title="Feet below surface"),
        xaxis_title="Report year", height=400, hovermode="closest",
        legend=dict(orientation="h", y=1.08, x=0),
        margin=dict(t=30, l=0, r=0, b=0),
    )
    show_chart(fig)

    y0, y1 = int(year_range[0]), int(year_range[1])
    early_w, recent_w = (y0, y0 + 4), (y1 - 4, y1)
    early = data.loc[data["year"].between(*early_w), "static_level_ft"]
    recent = data.loc[data["year"].between(*recent_w), "static_level_ft"]
    note = (facts or {}).get("new_well_note")
    if note:
        st.info(note)
    elif y1 - y0 >= 10 and len(early) >= 10 and len(recent) >= 10:
        delta = recent.median() - early.median()
        direction = "deeper" if delta > 0 else "shallower"
        st.info(
            f"Median reported depth to water in new wells here was "
            f"**{abs(delta):,.0f} ft {direction}** in "
            f"{recent_w[0]}–{recent_w[1]} ({len(recent):,} wells) than in "
            f"{early_w[0]}–{early_w[1]} ({len(early):,} wells): "
            f"{early.median():,.0f} → {recent.median():,.0f} ft."
        )
    else:
        note = period_comparison_note(
            tuple(year_range) != st.session_state.get("gw_years_default"),
            y1 - y0, len(early), len(recent))
        if note:
            st.caption(note)
    st.caption(
        "Each point is a different, newly drilled well measured once at "
        "completion, so this is not a monitoring record of a single well. "
        "Shifts in where and how deep wells are drilled also move the median. "
        "Depth axis points down."
    )


def render_problem_water(near):
    st.subheader("Problem water reported nearby")
    flagged = near.dropna(subset=["injurious_constituents"])
    if flagged.empty:
        st.success(
            "No nearby reports noted injurious water. That is not a water-"
            "quality test; it means drillers didn't flag any."
        )
        return
    counts = (
        flagged["injurious_constituents"].str.split("; ").explode()
        .value_counts().rename_axis("Constituent")
        .reset_index(name="Reports")
    )
    nearest = (
        flagged.assign(c=flagged["injurious_constituents"].str.split("; "))
        .explode("c").groupby("c")["distance_mi"].min()
    )
    counts["Nearest (mi)"] = counts["Constituent"].map(nearest).round(1)
    st.dataframe(counts, hide_index=True, width="stretch")
    st.caption(
        f"{len(flagged):,} of {len(near):,} nearby reports "
        f"({len(flagged) / len(near):.1%}) flagged injurious water. "
        "Get water tested before relying on any well."
    )


def render_local_drillers(near, year_range):
    since = max(year_range[1] - 4, year_range[0])
    st.subheader(f"Who has drilled here since {since}")
    recent = near[(near["year"] >= since) & near["company_name"].notna()]
    if recent.empty:
        st.info("No attributed reports in this period.")
        return
    table = (
        recent.groupby("company_name")
        .agg(Reports=("report_id", "size"),
             **{"Median depth (ft)": ("total_depth_ft", "median")},
             **{"Latest year": ("year", "max")})
        .sort_values("Reports", ascending=False)
        .head(10).reset_index()
        .rename(columns={"company_name": "Company"})
    )
    table["Median depth (ft)"] = table["Median depth (ft)"].round(0)
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(
        "Name variants that differ only in case, punctuation, or a legal "
        "suffix are combined. Report counts are not a quality rating. See the "
        "Company Explorer page for any company's footprint."
    )


def render_site_notes():
    with st.expander("About the nearby-well data"):
        st.markdown(
            """
            **Source:** Texas Water Development Board (TWDB) Submitted
            Drillers Reports (SDR), 2001–present: borehole, water-level,
            well-test, lithology, and injurious-constituent tables.

            **What it is:** a summary of what drillers reported for nearby
            wells. It is **not** a hydrogeologic assessment, a guarantee
            that water exists at a site, or a water-quality test.

            **Depth to water:** the static water level the driller
            reported at completion. Wells reported as artesian
            (flowing) are excluded. Levels deeper than the reported hole
            were dropped as inconsistent.

            **Yield:** the highest yield reported per well. Most are short
            jetted or estimated tests, which differ from sustained pumping
            capacity.

            **Lithology:** driller descriptions are free text. Older
            records written as "15-30 Clay" have their depths recovered from
            the text. Each description is grouped by keyword: modifiers such
            as "sandy" are dropped, and the first material named wins.

            **Locations:** TWDB does not verify locations. Coordinates are
            rounded to roughly 100 m and are not included in downloads.
            """
        )


# ---------------------------------------------------------
# STATEWIDE TRENDS
# ---------------------------------------------------------

MIN_CELL_PERIOD_REPORTS = 3
MIN_MATCHED_CELLS = 3


@st.cache_data
def county_level_change(wells):
    """Early vs recent depth to water, two ways.

    raw: all wells in the county in each period (sensitive to drilling
         moving to new areas).
    matched: change computed inside each 0.05° grid cell that has wells in
         both periods, then the median across cells. Wells are compared
         only with wells in the same place.
    """
    max_year = int(wells["year"].max())
    recent_period = (max_year - RECENT_YEARS + 1, max_year)
    src = wells[
        wells["water_supply_use"] & ~wells["artesian"]
        & (wells["location_error"] == 0)
        & wells["static_level_ft"].notna()
        & (wells["county"] != "Unknown")
    ]
    src = src.assign(period=np.select(
        [src["year"].between(*EARLY_PERIOD), src["year"].between(*recent_period)],
        ["early", "recent"], default="",
    ))
    src = src[src["period"] != ""]

    raw = (
        src.groupby(["county", "period"], observed=True)["static_level_ft"]
        .agg(["median", "size"]).unstack("period")
    )
    raw.columns = [f"{p}_{stat}" for stat, p in raw.columns]
    raw = raw.rename(columns={"early_median": "early_median",
                              "early_size": "early_n",
                              "recent_size": "recent_n"})
    raw = raw.dropna()
    raw = raw[(raw["early_n"] >= MIN_COUNTY_PERIOD_REPORTS)
              & (raw["recent_n"] >= MIN_COUNTY_PERIOD_REPORTS)]
    raw["raw_change_ft"] = raw["recent_median"] - raw["early_median"]

    cells = (
        src.groupby(["county", "grid_latitude", "grid_longitude", "period"],
                    observed=True)["static_level_ft"]
        .agg(["median", "size"]).unstack("period").dropna()
    )
    cells = cells[(cells[("size", "early")] >= MIN_CELL_PERIOD_REPORTS)
                  & (cells[("size", "recent")] >= MIN_CELL_PERIOD_REPORTS)]
    cells["change"] = cells[("median", "recent")] - cells[("median", "early")]
    matched = (
        cells.groupby(level="county", observed=True)["change"]
        .agg(matched_change_ft="median", matched_cells="size")
    )
    matched.columns = ["matched_change_ft", "matched_cells"]
    matched = matched[matched["matched_cells"] >= MIN_MATCHED_CELLS]

    out = raw.join(matched, how="left").reset_index()
    out["change_ft"] = out["matched_change_ft"]
    both = out["matched_change_ft"].notna()
    out["methods_agree"] = np.where(
        both,
        np.where(
            (np.sign(out["raw_change_ft"]) == np.sign(out["matched_change_ft"]))
            | ((out["raw_change_ft"].abs() < 10)
               & (out["matched_change_ft"].abs() < 10)),
            "Yes", "No",
        ),
        "No matched cells",
    )
    out = out.merge(county_centers(wells), on="county", how="left")
    out["county"] = out["county"].astype(str)
    return out, recent_period


def counties_to_watch(change, n=8):
    """Markdown links to the counties where new wells find water deepest,
    each opening that county in Land check (?county= is already supported
    by the Land check page). Counties whose monitored wells also show
    deeper water are marked ✓."""
    from urllib.parse import quote
    parts = []
    for _, row in change.nlargest(n, "change_ft").iterrows():
        if row["change_ft"] <= 0:
            continue
        county = str(row["county"])
        confirmed = (row.get("monitoring_confirms") == "Yes"
                     if "monitoring_confirms" in row else False)
        parts.append(
            f"[{county}](?page=Land+check&county={quote(county)}) "
            f"+{row['change_ft']:,.0f} ft"
            + (" ✓" if confirmed else ""))
    return " · ".join(parts)


def render_statewide_trends(wells):
    change, recent_period = county_level_change(wells)
    early_label = f"{EARLY_PERIOD[0]}–{EARLY_PERIOD[1]}"
    recent_label = f"{recent_period[0]}–{recent_period[1]}"

    st.subheader("Where are new wells finding water deeper than before?")
    st.write(
        "**What this means for a buyer:** where recent wells find water "
        "deeper than older wells did, a well drilled on your tract may need "
        "to go deeper, which costs more, and the water supply may be under "
        "strain. Before you buy in a red county, ask the local groundwater "
        "district and a well driller what they see.")
    st.write(
        f"Reported depth to water in new water-supply wells, "
        f"**{recent_label}** compared with **{early_label}**, measured "
        "**within the same ~3.5-mile grid cells** so that drilling moving to "
        "new areas doesn't masquerade as a trend. A county needs at least "
        f"{MIN_MATCHED_CELLS} cells with {MIN_CELL_PERIOD_REPORTS}+ reports in "
        "both periods."
    )
    if water_context.available():
        change = change.merge(water_context.county_monitored_change(),
                              on="county", how="left")
        has_monitor = change["monitored_change_ft"].notna()
        change["monitoring_confirms"] = np.where(
            ~has_monitor | change["change_ft"].isna(), "No monitored wells",
            np.where(
                np.sign(change["monitored_change_ft"])
                == np.sign(change["change_ft"]),
                "Yes", "No",
            ),
        )
    all_compared = change
    change = change.dropna(subset=["change_ft"])
    if change.empty:
        st.info("Not enough data to compare periods.")
        return

    deeper = change[change["change_ft"] > 0]
    agree = change[change["methods_agree"] == "Yes"]
    # A wrapping row of content-width stats: on narrow screens they move
    # to a new line instead of cutting off their labels and values.
    stats = st.container(horizontal=True, gap="medium")
    stats.metric("Counties compared", f"{len(change):,}", width="content",
                 help=f"{len(all_compared) - len(change):,} more counties "
                      "have enough reports overall but too few matched "
                      "cells.")
    stats.metric(
        "Counties with deeper water", f"{len(deeper):,}",
        width="content",
        help="Counties whose median within-cell change is deeper.",
    )
    stats.metric(
        "Median change",
        f"{change['change_ft'].median():+,.0f} ft",
        width="content",
        help="Positive = deeper water in recent reports, same places.",
    )
    stats.metric(
        "Same answer both ways", f"{len(agree) / len(change):.0%}",
        width="content",
        help="Share of counties where the same-place comparison and the "
             "simple all-wells comparison point the same way (or both are "
             "within ±10 ft). Disagreement means the raw trend was driven "
             "by where drilling moved.",
    )
    if "monitoring_confirms" in change:
        checked = deeper[deeper["monitoring_confirms"] != "No monitored wells"]
        confirmed = checked[checked["monitoring_confirms"] == "Yes"]
        stats.metric(
            "Also seen in monitored wells",
            f"{len(confirmed)} of {len(checked)}",
            width="content",
            help="Of the counties where new wells find water deeper, how "
                 "many also show deeper water in TWDB-monitored wells (the "
                 "same wells measured in 2001–2010 and 2017–2026; at least 5 "
                 "wells). The remaining deepening counties have no "
                 "monitoring check.",
        )

    watch = counties_to_watch(change)
    if watch:
        st.markdown("**Counties to watch** (largest deepening; ✓ = "
                    "state-monitored wells agree; click one to open it in "
                    "Land check): " + watch)
    limit = float(change["change_ft"].abs().quantile(.95))
    fig = px.scatter_map(
        change, lat="latitude", lon="longitude", color="change_ft",
        size="recent_n", size_max=22,
        color_continuous_scale=DIVERGING, range_color=(-limit, limit),
        custom_data=["latitude", "longitude"],
        hover_name="county",
        hover_data={"change_ft": ":+,.0f", "raw_change_ft": ":+,.0f",
                    "matched_cells": ":,", "methods_agree": True,
                    **({"monitored_change_ft": ":+,.0f",
                        "monitored_wells": ":,"}
                       if "monitored_change_ft" in change else {}),
                    "early_n": ":,", "recent_n": ":,", "latitude": False,
                    "longitude": False},
        labels={"change_ft": "Same-place change (ft)",
                "raw_change_ft": "All-wells change (ft)",
                "matched_cells": "Matched cells",
                "methods_agree": "Both comparisons agree",
                "monitored_change_ft": "Monitored wells change (ft)",
                "monitored_wells": "Monitored wells",
                "early_n": f"Reports {early_label}",
                "recent_n": f"Reports {recent_label}"},
    )
    texas_map_layout(fig)
    fig.update_layout(coloraxis_colorbar=dict(title="Change<br>(ft)",
                                              thickness=12))
    _clickable_chart(fig, "gw_trend_map")
    st.caption(
        "Red: water found deeper recently. Blue: shallower. Dot size: "
        "recent report count. Dots sit at each county's median reported "
        "well location. Click a county, then choose \"Use this point\" to "
        "open it in Land check."
    )

    left, right = st.columns(2)
    for col, data, label in [
        (left, change.nlargest(10, "change_ft"), "Largest deepening"),
        (right, change.nsmallest(10, "change_ft"), "Largest rise"),
    ]:
        with col:
            st.markdown(f"**{label}**")
            st.dataframe(
                data[[c for c in [
                    "county", "change_ft", "raw_change_ft",
                    "monitored_change_ft", "monitoring_confirms",
                ] if c in data]].round(0).rename(
                    columns={
                        "county": "County",
                        "change_ft": "New wells, same place (ft)",
                        "raw_change_ft": "All new wells (ft)",
                        "monitored_change_ft": "Monitored (ft)",
                        "monitoring_confirms": "Monitoring agrees?",
                    }),
                hide_index=True, width="stretch",
            )

    st.download_button(
        "Download county comparison (CSV)",
        data=all_compared.drop(columns=["latitude", "longitude"])
        .to_csv(index=False).encode("utf-8"),
        file_name="county_depth_to_water_change.csv",
        mime="text/csv",
        width="stretch",
    )

    st.warning(
        "Read this as a signal to investigate, not a measurement of aquifer "
        "decline. Even within a grid cell, each period compares *different* "
        "new wells, which may tap different depths or aquifers. Where the "
        "TWDB-monitored wells move the same way, the signal is much "
        "sturdier."
    )
