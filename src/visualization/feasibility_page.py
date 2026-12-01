"""Development feasibility tab (inside the Groundwater Site Check)."""

import html
from datetime import date

import numpy as np
import plotly.graph_objects as go
import streamlit as st

import feasibility as fz
import geo
import water_context
from common import CHART_CONFIG
from matching.floodplain import flood_zones
from matching.parcels import identify_parcel
from matching.soils import CLASSES, plain_reason, septic_suitability

HIGH_CAPACITY_USES = ["Public Supply", "Irrigation", "Industrial"]
YIELD_SEARCH_MI = 5


@st.cache_data(ttl=24 * 3600, show_spinner="Looking up the tract…")
def parcel_with_outline(lat, lon):
    return identify_parcel(lat, lon, timeout=15, with_geometry=True)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner="Reading the soil survey…")
def soils_for(rings_key):
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return septic_suitability(rings, timeout=45)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner="Checking FEMA flood maps…")
def flood_for(rings_key):
    rings = [[list(pt) for pt in ring] for ring in rings_key]
    return flood_zones(rings, timeout=45)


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
    inside = sorted({p.get("pwsName") for p in geo.locate(systems, lon, lat)
                     if p.get("pwsName")})
    nearest = None
    if not inside:
        nearest = geo.nearest_feature_mi(systems, lon, lat, "pwsName", 25)
    return {"inside": inside, "nearest": nearest}


def _outline_map(parcel, lat, lon, flood=None):
    fig = go.Figure()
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
                line=dict(width=2, color="#1b64be"), hoverinfo="skip",
                name="Tract"))
    fig.add_trace(go.Scattermap(lat=[lat], lon=[lon], mode="markers",
                                marker=dict(size=12, color="#ec4647"),
                                hovertemplate="Site point<extra></extra>"))
    span = 0.01
    if parcel and parcel.get("rings"):
        pts = np.asarray(parcel["rings"][0])
        span = max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1]), 0.003)
    zoom = float(np.clip(np.log2(360 / (span * 3)) - 0.5, 8, 17))
    fig.update_layout(map=dict(style="carto-positron",
                               center=dict(lat=lat, lon=lon), zoom=zoom),
                      height=360, margin=dict(r=0, t=0, l=0, b=0),
                      showlegend=False)
    st.plotly_chart(fig, width="stretch", config=CHART_CONFIG)


def render(wells, lat, lon, radius, within_radius):
    st.markdown("#### How many homes can this land support on its water?")
    st.write(
        "Lot yield and water-supply options for the tract at the site "
        "point, from the groundwater district's rules, TCEQ public water "
        "system rules, nearby well tests and utility service areas."
    )
    state = fz.load_state_rules()
    params = fz.load_district_params()

    parcel = None
    try:
        parcel = parcel_with_outline(round(lat, 5), round(lon, 5))
    except Exception:
        st.caption("The statewide parcel service didn't respond; enter the "
                   "acreage yourself.")

    flood = None
    if parcel and parcel.get("rings"):
        try:
            flood = flood_for(rings_key(parcel))
        except Exception:
            flood = {"error": True}

    map_col, input_col = st.columns([3, 2])
    with map_col:
        _outline_map(parcel, lat, lon, flood)
        if flood and flood.get("flood_rings"):
            st.caption("Red: FEMA 1% annual chance floodplain (Special "
                       "Flood Hazard Area).")
    parcel_acres = None
    if parcel:
        mapped = (geo.rings_area_acres(parcel["rings"])
                  if parcel.get("rings") else None)
        parcel_acres = parcel.get("acres") or mapped
    with input_col:
        if parcel:
            st.caption(
                f"Tract: {parcel_acres:,.1f} acres on the appraisal roll"
                + (f" ({mapped:,.1f} mapped)" if mapped else "")
                + f" · {parcel['owner_type']} owner · "
                f"{(parcel.get('appraisal_district') or '').title()}"
            )
        else:
            st.caption("No parcel found at the site point. Click inside "
                       "the tract on the Site check map, or enter acres.")
        acres = st.number_input(
            "Acres to develop", min_value=0.01, max_value=50_000.0,
            value=float(min(max(round(parcel_acres or 40.0, 2), 0.01),
                            50_000.0)),
            step=1.0,
            key=f"fz_acres_{round(lat, 4)}_{round(lon, 4)}",
            help="Defaults to the tract at the site point. Change it for an "
                 "assemblage or a partial tract.")
        target = st.number_input(
            "Target lot size (acres)", min_value=0.1, max_value=200.0,
            value=1.0, step=0.25, key="fz_target_lot")
        exclude_flood = st.checkbox(
            "Leave the 1% floodplain out of buildable land", value=True,
            key="fz_exclude_flood",
            help="Lots and septic systems in the FEMA floodplain face "
                 "special requirements; most developers plan around it.")
        homes_per_well = st.slider(
            "Homes per shared well", 2, 14, 4, key="fz_homes_per_well",
            help="TCEQ counts 15 or more connections (or 25+ people) as a "
                 "public water system.")
        with st.expander("Assumptions"):
            usable = st.slider("Usable share of the land", 0.5, 1.0, 0.85,
                               0.05, key="fz_usable",
                               help="Land left for lots after roads, "
                                    "drainage and right-of-way.")
            persons = st.number_input("People per home", 1.0, 6.0, 2.8, 0.1,
                                      key="fz_persons",
                                      help="About the Texas average "
                                           "household size (Census ACS).")
            gpd = st.number_input("Water use, gallons per person per day",
                                  30.0, 400.0, 100.0, 10.0, key="fz_gpd",
                                  help="An assumption for planning, not a "
                                       "rule. Lawn irrigation can raise it "
                                       "a lot.")
    assumptions = fz.Assumptions(usable, persons, gpd)

    regulation = {}
    try:
        regulation = water_context.regulation_facts(lat, lon)
    except FileNotFoundError:
        pass
    district_name = (regulation.get("gcds") or [None])[0]
    district = params.get(district_name) if district_name else None
    local = local_yields(wells, lat, lon, radius, within_radius)
    utility = utility_facts(lat, lon)

    sfha = (flood or {}).get("sfha_share") or 0.0
    buildable = acres * (1 - sfha) if exclude_flood else acres
    county = (parcel or {}).get("county") or county_from_wells(
        wells, lat, lon, within_radius)
    septic_rules = fz.septic_rules_for(county)
    private, public, strategies = fz.evaluate(
        buildable, target, district, state, local, utility, assumptions,
        homes_per_well, district_name, septic_rules)

    st.divider()
    st.markdown("#### Lot yield")
    render_flood(flood, acres, exclude_flood)
    st.caption(f"District: {district_name or 'none'} · usable land "
               f"{private['usable_acres']:,.1f} acres after an "
               f"{assumptions.usable_share:.0%} allowance for roads and "
               "drainage (subdivided tracts only).")
    wells_col, public_col = st.columns(2)
    for col, info, title in [
        (wells_col, private, "Homes on private wells"),
        (public_col, public, "Homes on public water"),
    ]:
        with col.container(border=True):
            st.markdown(f"**{title}**")
            m1, m2 = st.columns(2)
            m1.metric("Maximum lots", f"{info['max_lots']:,}")
            m2.metric("Lot size", f"{info['lot_acres']:,.2f} ac")
            why = [f"Set by **{info['binding']}**."]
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
    if district_name and not district:
        st.warning(f"{district_name} isn't in the app's cited rules dataset "
                   "yet, so district limits aren't applied. Check its rules "
                   "before relying on this lot count.")
    elif not district_name:
        st.info("No groundwater district covers this site: no district "
                "permits or spacing, but state well standards apply.")

    soils = render_soils(parcel)
    render_septic_rules(septic_rules, county, private["max_lots"])

    st.markdown("#### Water-supply options")
    cols = st.columns(2)
    for i, result in enumerate(strategies):
        with cols[i % 2].container(border=True):
            badge = {"Likely": "🟢 Likely",
                     "Possible with permits": "🟡 Possible with permits",
                     "Unlikely": "🔴 Unlikely",
                     "Check district rules": "⚪ Check district rules"}.get(
                         result.feasible,
                                                    result.feasible)
            st.markdown(f"**{result.name}** · {badge}")
            if result.wells:
                st.caption(f"About {result.wells:,} well(s)")
            for finding in result.findings:
                cite = (f" <span style='opacity:0.7'>({html.escape(finding.cite, quote=False)})"
                        "</span>" if finding.cite else "")
                st.markdown(f"{fz.ICON[finding.status]} "
                            f"{html.escape(finding.text, quote=False)}{cite}",
                            unsafe_allow_html=True)

    if not state:
        st.caption("State public water system rules are not loaded yet; "
                   "community-system sizing is omitted.")
    else:
        st.caption(
            "State rules: TCEQ 30 TAC Ch. 290 and 230, TDLR 16 TAC Ch. 76, "
            "Texas Water Code Ch. 13 and Local Government Code §232.0032, "
            f"retrieved {(state.get('retrieved_at_utc') or '')[:10]}. "
            + state.get("source_note", "")
            + " District rules: quoted and verified against each district's "
            "adopted rules PDF.")
    st.download_button(
        "📄 Download developer feasibility report (open and print to PDF)",
        data=report_html(lat, lon, parcel, acres, private, public,
                         strategies, district_name, district, assumptions,
                         local, state, soils,
                         septic_rules, flood).encode("utf-8"),
        file_name=f"feasibility_{lat:.3f}_{lon:.3f}.html",
        mime="text/html", type="primary", width="stretch",
    )
    st.caption(
        "A screening estimate from public records, not engineering, "
        "geoscience, legal or survey work, and not to be represented as "
        "such. Lot counts ignore road layout, frontage, drainage design and "
        "county platting rules beyond those cited; Texas requires licensed "
        "professionals for plat groundwater certifications and septic site "
        "evaluations. Confirm with the groundwater district, county and "
        "TCEQ. Use is subject to the Terms of Service."
    )


def report_html(lat, lon, parcel, acres, private, public, strategies,
                district_name, district, assumptions, local, state,
                soils=None, septic_rules=None, flood=None):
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
                     f"{parcel.get('acres') or '—'} acres · "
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
        wells = f" · about {result.wells:,} well(s)" if result.wells else ""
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
Texas Physical Economy Observatory</p>
<h2>Lot yield</h2><table>{table}</table>{district_note}{soils_html}
<h2>Water-supply options</h2>{''.join(cards)}
<h2>Sources</h2><ul class="fine">
<li>Groundwater district rules: cited sections above, verified word for word
against the district's adopted rules PDF.</li>{sources}
<li>TWDB Submitted Drillers Reports (well tests); TWDB Water Service Boundary
Viewer and PUC CCNs (utility service areas); TxGIO StratMap Land Parcels.</li>
</ul>
<p class="fine">Screening estimate from public records. It is not engineering, geoscience, hydrogeologic, surveying, appraisal or legal work, is not sealed or certified by a licensed professional, and must not be represented as such. Rules change; confirm every requirement with the agency. Use of this report is subject to the Texas Physical Economy Observatory Terms of Service. Lot counts ignore road layout, frontage,
drainage design and county platting rules beyond those cited. Texas requires
licensed professionals for groundwater availability certifications and
septic site evaluations. Confirm with the groundwater district, the county,
the floodplain administrator and TCEQ.</p>
</body></html>"""
