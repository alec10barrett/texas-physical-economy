"""Tract checks and development feasibility for the Land check page."""

import html
from datetime import date
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from wording import plural, word

import edwards
import feasibility as fz
import lot_range
import geo
import water_context
import buyer_checks
import example_snapshots as snapshots
from utilities import split_systems
from common import CHART_CONFIG, basemap, map_line_color, run_in_threads
from matching.floodplain import flood_zones
from matching.oilgas import surface_constraints
from matching.topography import terrain
from matching.parcels import identify_parcel, record_problem
from matching.soils import CLASSES, plain_reason, septic_suitability
from costs.config import load_config

HIGH_CAPACITY_USES = ["Public Supply", "Irrigation", "Industrial"]
YIELD_SEARCH_MI = 5


@st.cache_data(ttl=24 * 3600, show_spinner="Looking up the tract…")
def parcel_with_outline(lat, lon):
    return snapshots.cached(
        "parcel", (lat, lon),
        lambda: identify_parcel(lat, lon, timeout=15, with_geometry=True))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner="Reading the soil survey…")
def soils_for(rings_key):
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return snapshots.cached("soils", rings_key,
                            lambda: septic_suitability(rings, timeout=45))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner="Checking FEMA flood maps…")
def flood_for(rings_key):
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return snapshots.cached("flood", rings_key,
                            lambda: flood_zones(rings, timeout=45))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner="Checking pipelines and "
               "horizontal wells…")
def constraints_for(rings_key):
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return snapshots.cached("constraints", rings_key,
                            lambda: surface_constraints(rings, timeout=30))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def terrain_for(rings_key):
    """Runs with every tract check (in parallel with flood, pipelines and
    soils). Failures raise and aren't cached, so a reload retries."""
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return snapshots.cached("terrain", rings_key,
                            lambda: terrain(rings, timeout=30, retries=2))


def rings_key(parcel):
    return tuple(tuple(tuple(pt[:2]) for pt in ring)
                 for ring in parcel["rings"])


SOIL_COLORS = {"Not limited": "#008a17", "Somewhat limited": "#f2a600",
               "Very limited": "#ec4647", "Not rated": "#9c9c9c"}


def render_soils(parcel):
    st.markdown("#### Septic suitability of the soils")
    if not parcel or not parcel.get("rings"):
        st.caption("Soil ratings need a mapped tract outline.")
        return None
    key = tuple(tuple(tuple(pt[:2]) for pt in ring)
                for ring in parcel["rings"])
    try:
        soils = soils_for(key)
    except Exception:
        st.caption("The USDA soil survey service didn't respond; try again "
                   "later.")
        return None
    if not soils:
        st.caption("No soil survey data for this tract.")
        return None
    summary = soils["summary"]
    cols = st.columns(len(CLASSES))
    for col, name in zip(cols, CLASSES):
        col.metric(name, f"{summary.get(name, 0):.0%}",
                   help="Share of the tract's area in soil map units "
                        "whose main components carry this rating for "
                        "conventional septic drain fields.")
    very = summary.get("Very limited", 0)
    reasons = [plain_reason(r) for r, share in soils["reasons"]
               if share >= 0.1][:4]
    if very >= 0.5:
        st.warning(
            f"{very:.0%} of the tract is rated very limited for a "
            "conventional septic drain field"
            + (f" ({', '.join(reasons)})" if reasons else "")
            + ". Expect many lots to need an engineered system (for example "
            "low-pressure dosing, drip, or aerobic treatment with spray), "
            "designed after an on-site soil evaluation. That mostly adds "
            "cost and maintenance; it rarely rules a lot out, but it can "
            "shape where houses and drain fields go.")
    elif reasons:
        st.info("Main soil limitations: " + ", ".join(reasons) + ".")
    with st.expander("Soil map units on this tract"):
        st.dataframe(
            [{"Soil map unit": u["name"], "Share of tract": u["share"],
              "Septic rating": u["rating"],
              "Limits": ", ".join(plain_reason(r) for r in u["reasons"])}
             for u in soils["units"]],
            hide_index=True, width="stretch",
            column_config={"Share of tract": st.column_config.NumberColumn(
                format="percent")})
    st.caption(
        "USDA NRCS soil survey (SSURGO) via Soil Data Access, "
        "interpretation 'ENG - Septic Tank Absorption Fields'. Soil survey "
        "maps are generalized (map units mix soils); Texas requires an "
        "on-site soil evaluation for every septic permit.")
    return soils


def render_flood(flood, acres, excluded):
    st.markdown("#### Floodplain")
    if flood is None:
        st.caption("Flood zones need a mapped tract outline.")
        return
    if flood.get("error"):
        st.warning("FEMA's flood map service didn't respond, so the "
                   "floodplain isn't accounted for. Try again shortly.")
        return
    if not flood.get("mapped"):
        st.warning("FEMA has no digital flood map (NFHL) for this tract. "
                   "That means unmapped, not risk-free; check the county's "
                   "paper maps or a drainage study.")
        return
    sfha, floodway = flood["sfha_share"], flood["floodway_share"]
    c1, c2, c3 = st.columns(3)
    c1.metric("In the 1% floodplain", f"{sfha:.0%}",
              help=f"About {acres * sfha:,.1f} of {acres:,.1f} acres.")
    c2.metric("In the floodway", f"{floodway:.0%}",
              help="The channel and adjacent land that must stay clear to "
                   "carry the base flood; building there is the most "
                   "restricted.")
    c3.metric("Buildable after floodplain",
              f"{acres * (1 - sfha):,.1f} ac" if excluded else
              f"{acres:,.1f} ac (not excluded)")
    zones = ", ".join(f"{z} {v:.0%}" for z, v in sorted(
        flood["zones"].items(), key=lambda kv: -kv[1]) if v >= 0.01)
    notes = []
    if flood["zones"].get("A", 0) >= 0.01:
        notes.append("Zone A is an approximate study with no published "
                     "base flood elevation; an engineer must determine it "
                     "before building or placing septic systems there.")
    if sfha >= 0.01:
        notes.append("Septic systems in the floodplain fall under special "
                     "planning requirements (30 TAC §285.31(c)(2)), and "
                     "some counties bar them there.")
    if sfha >= 0.5:
        st.warning(f"{sfha:.0%} of the tract is in FEMA's 1% annual chance "
                   "floodplain. " + " ".join(notes))
    elif notes:
        st.info(" ".join(notes))
    st.caption(f"FEMA National Flood Hazard Layer zones on this tract: "
               f"{zones}. Shares estimated from {flood['samples']:,} sample "
               "points inside the tract outline. Flood maps change through "
               "map revisions and letters of map change; confirm with the "
               "floodplain administrator.")


# County rules that exclude steep land (cited from the verified county data).
COUNTY_SLOPE_HINTS = {
    "Bastrop": (10, "Bastrop County excludes slopes over 10% from the rural "
                    "lot-size average."),
    "Parker": (15, "Parker County excludes land over 15% slope from a lot's "
                   "septic (sanitation) area."),
}


def render_pipelines(constraints, easement_ft):
    """Pipelines and horizontal wells; returns easement acres to remove."""
    st.markdown("**Pipelines and mineral activity**")
    if constraints is None:
        st.caption("Needs a mapped tract outline.")
        return 0.0
    if constraints.get("error"):
        st.warning("The Railroad Commission map service didn't respond; "
                   "pipelines aren't accounted for. Try again shortly.")
        return 0.0
    crossing = constraints["crossing"]
    near = [p for p in constraints["pipelines"] if p["feet_inside"] == 0]
    c1, c2, c3 = st.columns(3)
    c1.metric("Pipelines crossing", f"{len(crossing)}",
              help=f"{constraints['pipeline_feet_inside']:,.0f} ft inside "
                   "the tract.")
    c2.metric(f"Within {constraints['buffer_ft']} ft (not crossing)",
              f"{len(near)}")
    c3.metric("Horizontal wells under the tract",
              f"{constraints['horizontal_under']}",
              help=f"{constraints['horizontal_nearby']} horizontal well "
                   f"paths within {constraints['nearby_mi']:g} mile.")
    easement_acres = (constraints["pipeline_feet_inside"] * easement_ft
                      / 43_560)
    if crossing:
        biggest = max((p.get("diameter_in") or 0) for p in crossing)
        st.warning(
            f"{plural(len(crossing), 'pipeline')} "
            f"{word(len(crossing), 'crosses', 'cross')} the tract for about "
            f"{constraints['pipeline_feet_inside']:,.0f} ft"
            + (f", up to {biggest:g} in. in diameter" if biggest else "")
            + f". At a {easement_ft} ft easement that sets aside about "
            f"{easement_acres:,.1f} acres. Get the recorded easement widths "
            "and the operators' crossing and setback requirements from the "
            "title work.")
        st.dataframe(
            [{"Operator": p["operator"], "Commodity": p["commodity"],
              "Diameter (in)": p["diameter_in"], "Status": p["status"],
              "Feet inside tract": round(p["feet_inside"])}
             for p in sorted(crossing, key=lambda p: -p["feet_inside"])],
            hide_index=True, width="stretch")
    if constraints["horizontal_under"]:
        st.info(
            f"{plural(constraints['horizontal_under'], 'horizontal well path')} "
            f"{word(constraints['horizontal_under'], 'runs', 'run')} "
            "beneath this tract, so the minerals under it are likely leased "
            "and producing.")
    st.caption(
        "Mineral ownership isn't in any free statewide dataset; it lives in "
        "county deed records. In Texas the mineral estate can be owned "
        "separately from the surface and carries the right to reasonably "
        "use the surface, so order a mineral title search and consider a "
        "surface-use or mineral waiver agreement before platting. Pipelines "
        "and well paths: Railroad Commission of Texas map service.")
    return easement_acres


def render_septic_rules(septic_rules, county, lots_private):
    st.markdown("#### Septic rules for this subdivision")
    state = (septic_rules or {}).get("state")
    if not state:
        st.caption("State septic rules aren't loaded; run "
                   "src/profiling/build_ossf_rules.py.")
        return
    local = septic_rules.get("local")
    lines = [
        ("ℹ️", f"Minimum lot size with a septic system: "
               f"{state['min_lot_private_well']:g} acre on a private well, "
               f"{state['min_lot_public_water']:g} acre on public water.",
         state["min_lot_cite"]),
        ("ℹ️", f"Septic drain fields must be "
               f"{state['drainfield_to_private_well_ft']:g} ft from a private "
               f"well and {state['drainfield_to_public_well_ft']:g} ft from a "
               "public water well.", state["separation_cite"]),
        ("ℹ️", state["planning_text"], state["planning_cite"]),
        ("ℹ️", state["site_eval_text"], state["site_eval_cite"]),
    ]
    family = state.get("family_partition") or {}
    if family and lots_private <= family.get("max_parts", 0):
        lines.append(("✅", f"A split into {family['max_parts']} or fewer "
                      f"tracts of {family['min_tract_acres']}+ acres for "
                      "relatives doesn't need planning materials.",
                      state["min_lot_cite"].replace("(a)(1)", "(b)(1)")))
    if local:
        params = local.get("params") or {}
        agent = local.get("authorized_agent") or f"{county} County"
        parts = []
        if params.get("min_lot_private_well"):
            parts.append(f"{_acres(params['min_lot_private_well'])} with a "
                         "private well")
        if params.get("min_lot_public_water"):
            parts.append(f"{_acres(params['min_lot_public_water'])} on "
                         "public water")
        text = (f"Septic permits here: {agent}"
                + (". Local minimum lots: " + " and ".join(parts) if parts
                   else "") + ". " + (params.get("notes") or ""))
        lines.append(("🏛️", text.strip(), params.get("cite") or ", ".join(
            d.get("title") or "" for d in local.get("documents", [])[:1])))
        if params.get("caution"):
            lines.append(("⚠️", params["caution"], ""))
        for name, label in [("stricter_than_state", "Stricter locally"),
                            ("system_restrictions", "System restrictions"),
                            ("subdivision_review", "Subdivision review"),
                            ("fees", "Fees")]:
            field = local.get("fields", {}).get(name)
            if field:
                lines.append(("ℹ️", f"{label}: {field['value']}",
                              field.get("section") or ""))
    else:
        lines.append(("⚠️", (f"{county} County's" if county else "The") +
                      " local septic order isn't in the app's dataset yet. "
                      "Local orders can require larger lots or specific "
                      "systems; check with the county.",
                      state.get("local_stricter_cite", "")))
    for icon, text, cite in lines:
        tail = (f" <span style='opacity:0.7'>({html.escape(cite, quote=False)})</span>"
                if cite else "")
        st.markdown(f"{icon} {html.escape(text, quote=False)}{tail}",
                    unsafe_allow_html=True)
    st.caption(
        "County orders cover unincorporated land; inside city limits the "
        "city's rules (and often city sewer) apply. "
        + state.get("source_note", ""))


def county_from_wells(wells, lat, lon, within_radius):
    """County of the nearest well reports, when no parcel is found."""
    for miles in (1, 3, 10):
        near = within_radius(wells, lat, lon, miles, "latitude", "longitude")
        counties = near["county"].astype(str)
        counties = counties[counties != "Unknown"]
        if len(counties):
            return counties.value_counts().index[0]
    return None


def _acres(value):
    return f"{value:g} acre" + ("" if value == 1 else "s")


def local_yields(wells, lat, lon, radius, within_radius):
    near = within_radius(wells, lat, lon, max(radius, YIELD_SEARCH_MI),
                         "latitude", "longitude")
    near = near[near["location_error"] == 0]
    domestic = near.loc[near["proposed_use"] == "Domestic",
                        "yield_gpm"].dropna()
    high = near.loc[near["proposed_use"].isin(HIGH_CAPACITY_USES),
                    "yield_gpm"].dropna()
    return {
        "domestic_yield_gpm": float(domestic.median()) if len(domestic) >= 5
        else None,
        "domestic_yield_n": len(domestic),
        "high_capacity_yield_gpm": float(high.median()) if len(high) >= 3
        else None,
        "high_capacity_n": len(high),
        "search_mi": max(radius, YIELD_SEARCH_MI),
    }


def utility_facts(lat, lon):
    try:
        layers = water_context.load_boundaries()
    except FileNotFoundError:
        return {}
    systems = layers.get("pws_service_areas", [])
    inside, institutional = split_systems(sorted(
        {p.get("pwsName") for p in geo.locate(systems, lon, lat)
         if p.get("pwsName")}))
    nearest = None
    if not inside:
        nearest = geo.nearest_feature_mi(systems, lon, lat, "pwsName", 25)
    return {"inside": inside, "nearest": nearest,
            "institutional": institutional}


def _outline_map(parcel, lat, lon, flood=None, constraints=None, height=360,
                 homesite=None):
    fig = go.Figure()
    for pipe in (constraints or {}).get("pipelines", []):
        for path in pipe.get("paths", []):
            path = np.asarray(path)
            fig.add_trace(go.Scattermap(
                lon=path[:, 0], lat=path[:, 1], mode="lines",
                line=dict(width=3, color="#6a4ce2"),
                hovertemplate=(f"{pipe.get('operator') or 'Pipeline'}"
                               f"<br>{pipe.get('commodity') or ''} · "
                               f"{pipe.get('diameter_in') or '?'} in"
                               "<extra></extra>"),
                name="Pipeline"))
    for rings in (flood or {}).get("flood_rings", []):
        for ring in rings:
            ring = np.asarray(ring)
            fig.add_trace(go.Scattermap(
                lon=ring[:, 0], lat=ring[:, 1], mode="lines", fill="toself",
                fillcolor="rgba(236,70,71,0.25)",
                line=dict(width=1, color="#ec4647"), hoverinfo="skip",
                name="1% floodplain"))
    if parcel and parcel.get("rings"):
        for ring in parcel["rings"]:
            ring = np.asarray(ring)
            fig.add_trace(go.Scattermap(
                lon=ring[:, 0], lat=ring[:, 1], mode="lines",
                fill="toself", fillcolor="rgba(37,125,224,0.12)",
                line=dict(width=2, color=map_line_color("#1b64be")),
                hoverinfo="skip",
                name="Tract"))
    fig.add_trace(go.Scattermap(lat=[lat], lon=[lon], mode="markers",
                                marker=dict(size=12, color="#ec4647"),
                                hovertemplate="Site point<extra></extra>"))
    if homesite and homesite.get("found"):
        flood_screened = (flood and not flood.get("error")
                          and flood.get("mapped") is True)
        hover = ("Approximate house-site screen point"
                 if flood_screened else
                 "Slope-screen point; flood not confirmed")
        fig.add_trace(go.Scattermap(
            lat=[homesite["lat"]], lon=[homesite["lon"]], mode="markers",
            marker=dict(size=14, color="#f2a600"),
            hovertemplate=(hover + "<br>Not a build approval; verify "
                           "easements, septic area and access<extra></extra>"),
            name="Approximate house-site screen point"))
    span = 0.01
    if parcel and parcel.get("rings"):
        pts = np.asarray(parcel["rings"][0])
        span = max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1]), 0.003)
    zoom = float(np.clip(np.log2(360 / (span * 3)) - 0.5, 8, 17))
    fig.update_layout(map=dict(style=basemap(),
                               center=dict(lat=lat, lon=lon), zoom=zoom),
                      height=height, margin=dict(r=0, t=0, l=0, b=0),
                      showlegend=False)
    st.plotly_chart(fig, width="stretch", config=CHART_CONFIG)


SLOPE_OPTIONS = {"Don't exclude slopes": None, "Over 30% (septic limit)": 30,
                 "Over 15%": 15, "Over 10%": 10}


def _slope_default(county):
    hint = COUNTY_SLOPE_HINTS.get(county)
    return (f"Over {hint[0]}%" if hint and hint[0] in (10, 15)
            else "Over 30% (septic limit)")


def acres_key(lat, lon):
    return f"fz_acres_{round(lat, 4)}_{round(lon, 4)}"


# Longest the check waits for the tract services (all run at once). A source
# that misses it counts as unavailable, so the range widens and confidence
# drops, instead of the page spinning; it still finishes in the background.
TRACT_DEADLINE_S = 40


def compute(wells, lat, lon, radius, within_radius):
    """Everything about the tract, using the current settings (or their
    defaults before the settings widgets are drawn)."""
    ss = st.session_state
    state = fz.load_state_rules()
    params = fz.load_district_params()
    R = {"lat": lat, "lon": lon, "state": state, "parcel": None,
         "parcel_error": False, "flood": None, "constraints": None,
         "soils": None, "soils_error": False, "terrain": None,
         "terrain_error": False}
    try:
        R["parcel"] = parcel_with_outline(round(lat, 5), round(lon, 5))
    except Exception:
        R["parcel_error"] = True
    parcel = R["parcel"]
    has_outline = bool(parcel and parcel.get("rings"))
    # The Census county and city lookup (cached; the buyer checks reuse it).
    R["county_census"], R["geo_error"] = None, False
    try:
        R["county_census"] = buyer_checks._geo(
            round(lat, 5), round(lon, 5))["county"]
    except Exception:
        R["geo_error"] = True
    if has_outline:
        key = rings_key(parcel)
        # The three tract services are independent: query them in parallel
        # (each is cached and has its own timeout).
        results = run_in_threads({"flood": lambda: flood_for(key),
                                  "constraints": lambda: constraints_for(key),
                                  "soils": lambda: soils_for(key),
                                  "terrain": lambda: terrain_for(key)},
                                 deadline=TRACT_DEADLINE_S)
        for name, result in results.items():
            if not isinstance(result, Exception):
                R[name] = result
            elif name == "soils":
                R["soils"], R["soils_error"] = None, True
            elif name == "terrain":
                R["terrain"], R["terrain_error"] = None, True
            else:
                R[name] = {"error": True}

    mapped = geo.rings_area_acres(parcel["rings"]) if has_outline else None
    R["mapped_acres"] = mapped
    R["parcel_acres"] = (parcel or {}).get("acres") or mapped
    # A parcel lookup that worked and found nothing: the point isn't inside
    # any parcel (open water, a road or right-of-way, unmapped land).
    R["no_parcel"] = not parcel and not R["parcel_error"]
    cfg = load_config(CHECKS_CFG)["parcel"]
    R["parcel_suspect"] = record_problem(
        parcel, mapped, cfg["max_record_to_outline_ratio"]["value"],
        cfg["min_land_value_per_acre"]["value"],
        cfg["value_check_min_acres"]["value"])
    if R["parcel_suspect"]:
        # Neither the record's acreage nor the outline's is trusted: homesite
        # counts wait for the buyer to enter the acreage.
        R["parcel_acres"] = None
    # County: the parcel record's, else the Census's for the point; nearby
    # wells only as a last resort, and then flagged as a guess. (A point
    # near a county line once read as the wrong county from its wells.)
    R["county"] = (parcel or {}).get("county")
    R["county_source"] = "parcel" if R["county"] else None
    if not R["county"]:
        R["county"] = R["county_census"]
        R["county_source"] = "census" if R["county"] else None
    if not R["county"]:
        R["county"] = county_from_wells(wells, lat, lon, within_radius)
        R["county_source"] = "wells" if R["county"] else None

    # Without a parcel there is no acreage to assume: lot yield waits for
    # the user to enter one (R["lots_ready"] is False until then).
    default_acres = (float(min(max(round(R["parcel_acres"], 2), 0.01),
                               50_000.0)) if R["parcel_acres"] else None)
    acres = ss.get(acres_key(lat, lon), default_acres)
    R["lots_ready"] = acres is not None
    inputs = {
        "acres": acres,
        "target": ss.get("fz_target_lot", 1.0),
        "exclude_flood": ss.get("fz_exclude_flood", True),
        "easement_ft": ss.get("fz_easement_ft", 50),
        "homes_per_well": ss.get("fz_homes_per_well", 4),
        "slope_choice": ss.get("fz_slope_cut", _slope_default(R["county"])),
    }
    R["inputs"] = inputs
    assumptions = fz.Assumptions(ss.get("fz_usable", 0.85),
                                 ss.get("fz_persons", 2.8),
                                 ss.get("fz_gpd", 100.0))
    R["assumptions"] = assumptions

    regulation = {}
    try:
        regulation = water_context.regulation_facts(lat, lon)
    except FileNotFoundError:
        pass
    R["regulation"] = regulation
    R["district_name"] = (regulation.get("gcds") or [None])[0]
    R["district"] = (params.get(R["district_name"])
                     if R["district_name"] else None)
    R["local"] = local_yields(wells, lat, lon, radius, within_radius)
    R["utility"] = utility_facts(lat, lon)

    flood, constraints, terrain_result = (R["flood"], R["constraints"],
                                          R["terrain"])
    sfha = ((flood or {}).get("sfha_share") or 0.0
            if inputs["exclude_flood"] else 0.0)
    pct = SLOPE_OPTIONS.get(inputs["slope_choice"])
    steep = (terrain_result["steep_share"][pct]
             if terrain_result and pct else 0.0)
    easement_acres = ((constraints or {}).get("pipeline_feet_inside", 0)
                      * inputs["easement_ft"] / 43_560
                      if constraints and not constraints.get("error")
                      else 0.0)
    R["septic_rules"] = fz.septic_rules_for(R["county"])
    try:
        R["edwards_shares"] = edwards.zones_at(
            lat, lon, parcel.get("rings") if has_outline else None)
    except Exception:
        R["edwards_shares"] = {}
    if R["edwards_shares"].get(edwards.RECHARGE):
        # 30 TAC 285.40(c)(1): 1 acre per house on the recharge zone, even
        # on public water.
        rules = dict(R["septic_rules"])
        cite = edwards.load_rules().get("rules", {}).get(
            "ossf_min_lot", {}).get("cite", "30 TAC §285.40(c)(1)")
        for key, source in [("min_lot_public_water", "min_lot_public_source"),
                            ("min_lot_private_well",
                             "min_lot_private_source")]:
            if (rules.get(key) or 0) < 1.0:
                rules[key], rules[source] = 1.0, cite
        R["septic_rules"] = rules
    if not R["lots_ready"]:
        R.update({"sfha_used": sfha, "steep_used": steep,
                  "easement_acres": easement_acres, "buildable": None,
                  "private": None, "public": None, "strategies": [],
                  "private_low": None})
        return R
    buildable = max(0.0, acres * (1 - sfha) * (1 - steep) - easement_acres)
    R.update({"sfha_used": sfha, "steep_used": steep,
              "easement_acres": easement_acres, "buildable": buildable})
    R["private"], R["public"], R["strategies"] = fz.evaluate(
        buildable, inputs["target"], R["district"], state, R["local"],
        R["utility"], assumptions, inputs["homes_per_well"],
        R["district_name"], R["septic_rules"])
    R["private_low"] = low_end_lots(R, buildable, inputs["target"], state,
                                    assumptions)
    return R


LOTS_CFG = Path(__file__).resolve().parents[2] / "config/lots.yaml"
CHECKS_CFG = Path(__file__).resolve().parents[2] / "config/checks.yaml"
COSTS_CFG = Path(__file__).resolve().parents[2] / "config/costs.yaml"


def low_end_lots(R, buildable, target, state, assumptions):
    """Conservative homesite count on wells and septic: more land for roads
    and, when soils point to (or may need) an engineered septic system, a
    lot big enough for a spray area and its separation distances
    (config/lots.yaml). The high end is R["private"]."""
    cfg = load_config(LOTS_CFG)
    soils = R.get("soils") or {}
    very = (soils.get("summary") or {}).get("Very limited", 0.0) \
        if soils else None
    engineered = lot_range.needs_engineered(
        very, load_config(COSTS_CFG)["septic"]["very_limited_share"]["value"],
        bool(R["edwards_shares"].get(edwards.RECHARGE)))
    well_line = (state or {}).get("private_well_property_line_ft")
    lot, usable = lot_range.low_end_settings(cfg, engineered, well_line,
                                             target)
    low_assumptions = fz.Assumptions(
        min(usable, assumptions.usable_share),
        assumptions.persons_per_home, assumptions.gpd_per_person)
    info = fz.lot_yield(buildable, lot, R["district"], state,
                        low_assumptions, "private", R["septic_rules"])
    info["max_lots"] = min(info["max_lots"], R["private"]["max_lots"])
    info.update({"engineered": engineered,
                 "engineered_lot_acres": lot_range.engineered_lot_acres(
                     cfg, well_line),
                 "spray_area_sqft": lot_range.spray_area_sqft(cfg),
                 "roads_share": 1 - low_assumptions.usable_share,
                 "well_to_line_ft": well_line,
                 "cfg": {k: cfg["septic_footprint"][k]
                         for k in cfg["septic_footprint"]}})
    return info


def render_map(R, height=360):
    _outline_map(R["parcel"], R["lat"], R["lon"], R["flood"],
                 R["constraints"], homesite=R.get("homesite"),
                 height=height)
    legend = []
    if R["flood"] and R["flood"].get("flood_rings"):
        legend.append("red: FEMA 1% annual chance flood zone")
    if R["constraints"] and R["constraints"].get("pipelines"):
        legend.append("purple: pipelines")
    if (R.get("homesite") or {}).get("found"):
        legend.append("amber: approximate house-site screening point")
    if legend:
        st.caption("Map: blue outline = the tract; " + "; ".join(legend)
                   + ".")


def render_inputs(R):
    """Settings for lot yield; values feed compute() on the next run."""
    lat, lon, parcel = R["lat"], R["lon"], R["parcel"]
    if parcel:
        mapped = R["mapped_acres"]
        st.caption(
            f"Tract: {R['parcel_acres']:,.1f} acres "
            + ("on the appraisal roll" if parcel.get("acres") and
               parcel.get("acres_source") == "legal" else
               "(parcel map area)" if parcel.get("acres") else
               "(area of the mapped outline)")
            + (f" ({mapped:,.1f} mapped)" if mapped else "")
            + f" · {parcel['owner_type']} owner · "
            f"{(parcel.get('appraisal_district') or '').title()}")
    else:
        st.caption("No parcel found at this point. Search an address inside "
                   "the tract, or enter acres.")
    if R["parcel_acres"]:
        st.number_input(
            "Acres to develop", min_value=0.01, max_value=50_000.0,
            value=float(R["inputs"]["acres"]), step=1.0,
            key=acres_key(lat, lon),
            help="Defaults to the tract. Change it for an assemblage or a "
                 "partial tract.")
    else:
        st.caption("Enter the tract's acreage in the homesites card above.")
    st.number_input("Target lot size (acres)", min_value=0.1,
                    max_value=200.0, value=1.0, step=0.25,
                    key="fz_target_lot")
    st.checkbox("Leave the flood zone out of buildable land", value=True,
                key="fz_exclude_flood",
                help="Lots and septic systems in FEMA's 1% annual chance "
                     "flood zone face special requirements.")
    st.number_input("Pipeline easement width to set aside (ft)", 0, 200, 50,
                    10, key="fz_easement_ft",
                    help="An assumption: easement widths vary by deed.")
    st.slider("Homes per shared well", 2, 14, 4, key="fz_homes_per_well",
              help="TCEQ counts 15 or more connections (or 25+ people) as a "
                   "public water system.")
    with st.expander("Assumptions"):
        st.slider("Usable share of the land", 0.5, 1.0, 0.85, 0.05,
                  key="fz_usable",
                  help="Land left for lots after roads, drainage and "
                       "right-of-way.")
        st.number_input("People per home", 1.0, 6.0, 2.8, 0.1,
                        key="fz_persons",
                        help="About the Texas average household size.")
        st.number_input("Water use, gallons per person per day", 30.0, 400.0,
                        100.0, 10.0, key="fz_gpd",
                        help="A planning assumption, not a rule.")


def render_constraints(R):
    acres = R["inputs"]["acres"] or R["parcel_acres"] or 0
    render_flood(R["flood"], acres, R["inputs"]["exclude_flood"])
    render_terrain_section(R)
    render_pipelines(R["constraints"], R["inputs"]["easement_ft"])
    if R["buildable"] is not None and R["buildable"] < acres:
        st.info(f"Buildable land for lot yield: **{R['buildable']:,.1f} of "
                f"{acres:,.1f} acres** after the constraints above"
                + (" (flood zone and slopes treated as independent, so "
                   "overlap may make this slightly conservative)."
                   if R["sfha_used"] and R["steep_used"] else "."))


def render_terrain_section(R):
    parcel = R["parcel"]
    st.markdown("**Slopes**")
    if not parcel or not parcel.get("rings"):
        st.caption("Slopes need a mapped tract outline.")
        return
    result = R["terrain"]
    if R.get("terrain_error"):
        st.warning("The USGS elevation service didn't respond (it's often "
                   "busy), so slopes weren't checked. Reload the page to "
                   "try again.")
        return
    if not result:
        st.caption("No elevation data inside this tract.")
        return
    share = result["steep_share"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Relief", f"{result['relief_ft']:,.0f} ft",
              help=f"Elevation {result['elev_min_ft']:,.0f}–"
                   f"{result['elev_max_ft']:,.0f} ft.")
    c2.metric("Over 10% slope", f"{share[10]:.0%}")
    c3.metric("Over 15% slope", f"{share[15]:.0%}")
    c4.metric("Over 30% slope", f"{share[30]:.0%}",
              help="TCEQ allows standard septic systems on slopes under "
                   "30%.")
    default = _slope_default(R["county"])
    st.selectbox("Leave steep land out of buildable land",
                 list(SLOPE_OPTIONS), index=list(SLOPE_OPTIONS).index(default),
                 key="fz_slope_cut")
    hint = COUNTY_SLOPE_HINTS.get(R["county"])
    if hint:
        st.caption(hint[1])
    st.caption(f"Slope computed from a {result['cell_m']:.0f} m elevation "
               f"grid ({result['cells']:,} cells inside the tract); small "
               "features like ditches and berms can read as steep.")


def render_lot_yield(R):
    if not R["lots_ready"]:
        st.info("Enter the tract's acreage in the homesites card above to "
                "estimate lots.")
        return
    private, public = R["private"], R["public"]
    st.caption(f"Usable land {private['usable_acres']:,.1f} acres after an "
               f"{R['assumptions'].usable_share:.0%} allowance for roads and "
               "drainage (subdivided tracts only).")
    wells_col, public_col = st.columns(2)
    for col, info, title in [
        (wells_col, private, "Homes on private wells"),
        (public_col, public, "Homes on public water"),
    ]:
        with col.container(border=True):
            st.markdown(f"**{title}**")
            m1, m2 = st.columns(2)
            low = R.get("private_low") if info is private else None
            if low and low["max_lots"] < info["max_lots"]:
                m1.metric("Lots (range)",
                          f"{low['max_lots']:,}–{info['max_lots']:,}",
                          help="Low end: "
                               f"{low['roads_share']:.0%} of land for new "
                               "roads"
                               + (f" and {low['engineered_lot_acres']:.2f}-"
                                  "acre lots that fit an engineered septic "
                                  "spray area and its separation distances"
                                  if low.get("engineered") is not False
                                  else "")
                               + ". See the homesites card for sources.")
            else:
                m1.metric("Maximum lots", f"{info['max_lots']:,}")
            m2.metric("Lot size", f"{info['lot_acres']:,.2f} ac")
            cite = (f" <span style='opacity:0.7'>"
                    f"({html.escape(info['binding_cite'], quote=False)})"
                    "</span>" if info.get("binding_cite") else "")
            st.markdown(f"**Why this lot size:** "
                        f"{html.escape(info['binding_text'], quote=False)}"
                        f"{cite}", unsafe_allow_html=True)
            why = []
            if info.get("septic_min_acres"):
                why.append(f"Septic minimum {info['septic_min_acres']:g} ac"
                           + (f" ({info['septic_min_source']})"
                              if info.get("septic_min_source") else "")
                           + ".")
            if info.get("well_min_acres"):
                why.append(f"District minimum {info['well_min_acres']:g} ac "
                           "per well.")
            if info.get("setback_ft"):
                src = ("district rule" if info["setback_source"] == "district"
                       else "state standard")
                why.append(f"Wells {info['setback_ft']:g} ft from property "
                           f"lines ({src})"
                           + (f", {info['spacing_ft']:g} ft from other wells"
                              if info.get("spacing_ft") else "")
                           + (f", {info['septic_ft']:g} ft from the septic "
                              "drain field" if info.get("septic_ft") else "")
                           + ".")
            st.markdown(" ".join(why))
            if info["max_lots"] == 0:
                st.warning("The tract is smaller than one lot at this size.")
    if R["district_name"] and not R["district"]:
        st.warning(f"{R['district_name']} isn't in the app's cited rules "
                   "dataset yet, so district limits aren't applied. Check its "
                   "rules before relying on this lot count.")
    elif not R["district_name"]:
        st.info("No groundwater district covers this site: no district "
                "permits or spacing, but state well standards apply.")


def render_strategies(R):
    if not R["strategies"]:
        st.info("Enter the tract's acreage to compare water-supply options.")
        return
    cols = st.columns(2)
    for i, result in enumerate(R["strategies"]):
        with cols[i % 2].container(border=True):
            badge = {"Likely": "🟢 Likely",
                     "Possible with permits": "🟡 Possible with permits",
                     "Unlikely": "🔴 Unlikely",
                     "Check district rules": "⚪ Check district rules"}.get(
                         result.feasible, result.feasible)
            st.markdown(f"**{result.name}** · {badge}")
            if result.wells:
                st.caption(f"About {plural(result.wells, 'well')}")
            for finding in result.findings:
                cite = (f" <span style='opacity:0.7'>"
                        f"({html.escape(finding.cite, quote=False)})</span>"
                        if finding.cite else "")
                st.markdown(f"{fz.ICON[finding.status]} "
                            f"{html.escape(finding.text, quote=False)}{cite}",
                            unsafe_allow_html=True)
    state = R["state"]
    if state:
        st.caption(
            "State rules: TCEQ 30 TAC Ch. 290 and 230, TDLR 16 TAC Ch. 76, "
            "Texas Water Code Ch. 13 and Local Government Code §232.0032, "
            f"retrieved {(state.get('retrieved_at_utc') or '')[:10]}. "
            + state.get("source_note", "")
            + " District rules: quoted and verified against each district's "
            "adopted rules PDF.")


def report_html(lat, lon, parcel, acres, private, public, strategies,
                district_name, district, assumptions, local, state,
                soils=None, septic_rules=None, flood=None,
                constraints=None, terrain_result=None):
    e = html.escape
    rows = [
        ("Location", f"{lat:.4f}, {lon:.4f}"),
        ("Acres evaluated", f"{acres:,.1f}"),
        ("Usable acres", f"{private['usable_acres']:,.1f} "
                         f"({assumptions.usable_share:.0%} assumption)"),
        ("Lots on private wells", f"{private['max_lots']:,} at "
                                  f"{private['lot_acres']:,.2f} acres (set "
                                  f"by {private['binding']})"),
        ("Lots on public water", f"{public['max_lots']:,} at "
                                 f"{public['lot_acres']:,.2f} acres (set by "
                                 f"{public['binding']})"),
        ("Groundwater district", district_name or "None"),
    ]
    if parcel:
        rows.append(("Tract on appraisal roll",
                     f"{parcel.get('acres') or 'no acreage recorded'}"
                     f"{' acres' if parcel.get('acres') else ''} · "
                     f"{parcel['owner_type']} owner"))
    if local.get("domestic_yield_gpm"):
        rows.append(("Typical home-well yield nearby",
                     f"{local['domestic_yield_gpm']:,.0f} gpm"))
    if local.get("high_capacity_yield_gpm"):
        rows.append(("Typical high-capacity well yield nearby",
                     f"{local['high_capacity_yield_gpm']:,.0f} gpm"))
    if flood and flood.get("mapped") and not flood.get("error"):
        rows.append(("FEMA 1% floodplain",
                     f"{flood['sfha_share']:.0%} of the tract "
                     f"(floodway {flood['floodway_share']:.0%}); zones "
                     + ", ".join(f"{z} {v:.0%}" for z, v in
                                 flood["zones"].items() if v >= 0.01)))
    elif flood and not flood.get("error"):
        rows.append(("FEMA floodplain", "No digital flood map for this "
                     "tract (unmapped, not risk-free)"))
    elif flood:
        rows.append(("FEMA floodplain", "Couldn't check: FEMA's flood map "
                     "didn't respond. Don't assume the tract is outside the "
                     "floodplain."))
    if not terrain_result and parcel and parcel.get("rings"):
        rows.append(("Topography", "Not checked (no elevation data, or the "
                     "USGS service didn't respond)"))
    if terrain_result:
        steep = terrain_result["steep_share"]
        rows.append(("Topography", f"{terrain_result['relief_ft']:,.0f} ft "
                     f"relief; {steep[10]:.0%} over 10% slope, "
                     f"{steep[15]:.0%} over 15%, {steep[30]:.0%} over 30% "
                     "(USGS 3DEP)"))
    if constraints and not constraints.get("error"):
        crossing = constraints["crossing"]
        rows.append(("Pipelines", (
            f"{len(crossing)} crossing the tract "
            f"({constraints['pipeline_feet_inside']:,.0f} ft inside): "
            + "; ".join(f"{p['operator']} {p['commodity'] or ''} "
                        f"{p['diameter_in'] or '?'} in"
                        for p in crossing[:5])) if crossing else
            "None crossing the tract (Railroad Commission)"))
        rows.append(("Mineral activity", (
            f"{plural(constraints['horizontal_under'], 'horizontal well path')} "
            f"under the tract, {constraints['horizontal_nearby']} within "
            f"{constraints['nearby_mi']:g} mi. Mineral ownership requires "
            "a title search.")))
    if constraints and constraints.get("error"):
        rows.append(("Pipelines", "Couldn't check: the Railroad Commission "
                     "pipeline map didn't respond."))
    local = (septic_rules or {}).get("local") or {}
    params = local.get("params") or {}
    if septic_rules:
        rows.append((
            "Septic minimum lot size",
            f"{septic_rules.get('min_lot_private_well') or '—'} ac with a "
            f"private well, {septic_rules.get('min_lot_public_water') or '—'}"
            f" ac on public water ("
            + (params.get("cite") or "30 TAC §285.4(a)(1)") + ")"
            + (f". {params['caution']}" if params.get("caution") else "")))
    rows.append(("Assumptions", f"{assumptions.persons_per_home} people "
                 f"per home, {assumptions.gpd_per_person:.0f} gal/person/day"))
    table = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>"
                    for k, v in rows)
    cards = []
    for result in strategies:
        items = "".join(
            f"<li>{fz.ICON[f.status]} {e(f.text)}"
            + (f" <span class='cite'>({e(f.cite)})</span>" if f.cite else "")
            + "</li>" for f in result.findings)
        wells = (f" · about {plural(result.wells, 'well')}" if result.wells
                 else "")
        cards.append(f"<h3>{e(result.name)} — {e(result.feasible)}{wells}"
                     f"</h3><ul>{items}</ul>")
    district_note = (f"<p>{e(district['notes'])}</p>" if district else "")
    soils_html = ""
    if soils:
        shares = " · ".join(f"{name}: {soils['summary'].get(name, 0):.0%}"
                            for name in CLASSES
                            if soils["summary"].get(name, 0) > 0)
        reasons = ", ".join(plain_reason(r) for r, v in soils["reasons"]
                            if v >= 0.1)
        soils_html = (
            "<h2>Septic suitability of the soils</h2>"
            f"<p>{e(shares)}" + (f". Main limits: {e(reasons)}" if reasons
                                 else "") + ".</p><p class='fine'>USDA "
            "NRCS soil survey, 'ENG - Septic Tank Absorption Fields'. "
            "'Very limited' usually means an engineered or aerobic system "
            "after an on-site soil evaluation, not that a lot can't be "
            "built.</p>")
    sources = "".join(
        f"<li>{e(s.get('title', ''))} — {e(s.get('url', ''))}</li>"
        for s in state.get("sources", []))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Development water feasibility — {lat:.4f}, {lon:.4f}</title>
<style>
 body {{ font: 14px/1.5 -apple-system, Segoe UI, Roboto, sans-serif;
        color: #1b1b1b; max-width: 800px; margin: 24px auto; padding: 0 16px; }}
 h1 {{ font-size: 22px; margin-bottom: 0; }}
 h2 {{ font-size: 16px; margin-top: 24px; border-bottom: 1px solid #ddd; }}
 h3 {{ font-size: 14px; margin-bottom: 4px; }}
 table {{ border-collapse: collapse; width: 100%; }}
 th, td {{ text-align: left; padding: 4px 8px; border-bottom: 1px solid #eee; }}
 th {{ width: 40%; color: #444; }}
 li {{ margin: 4px 0; list-style: none; }}
 .cite, .fine {{ color: #666; font-size: 12px; }}
</style></head><body>
<h1>Development water feasibility</h1>
<p class="fine">{lat:.4f}, {lon:.4f} · prepared {date.today():%B %d, %Y} ·
Texas Land Check</p>
<h2>Lot yield</h2><table>{table}</table>{district_note}{soils_html}
<h2>Water-supply options</h2>{''.join(cards)}
<h2>Sources</h2><ul class="fine">
<li>Groundwater district rules: cited sections above, verified word for word
against the district's adopted rules PDF.</li>{sources}
<li>TWDB Submitted Drillers Reports (well tests); TWDB Water Service Boundary
Viewer and PUC CCNs (utility service areas); TxGIO StratMap Land Parcels.</li>
</ul>
<p class="fine">Screening estimate from public records. It is not engineering, geoscience, hydrogeologic, surveying, appraisal or legal work, is not sealed or certified by a licensed professional, and must not be represented as such. Rules change; confirm every requirement with the agency. See the Terms & sources page of the Texas Land Check app for the notice that applies to this report. Lot counts ignore road layout, frontage,
drainage design and county platting rules beyond those cited. Texas requires
licensed professionals for groundwater availability certifications and
septic site evaluations. Confirm with the groundwater district, the county,
the floodplain administrator and TCEQ.</p>
</body></html>"""
