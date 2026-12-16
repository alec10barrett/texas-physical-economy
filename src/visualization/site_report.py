"""Land check water facts: one set of facts, used for the verdict card, the cost range,
and the downloadable report, so every place says the same thing."""

import html
from datetime import date

import numpy as np
import pandas as pd
import streamlit as st

from common import CORE_START_YEAR
from wording import and_list, plural, sentence_list

import example_snapshots as snapshots
import water_context
import water_rules
from costs.config import load_config
from costs.estimate import well_cost_range, well_depth_range
from costs.inputs import inputs_from_results
from matching.oilgas import nearby as oil_gas_nearby

# Consumer cost-guide ranges for Texas residential wells (2026). Sources
# disagree and vary by region and rock; they are defaults to edit, not quotes.
# Well rates come from the cost config (each with a source URL); the
# "Adjust rates" inputs can override them for this session.
_WATER = load_config()["water"]
COST_DEFAULTS = {
    "drill_per_ft": (float(_WATER["drill_per_ft"]["low"]),
                     float(_WATER["drill_per_ft"]["high"])),
    "casing_per_ft": (float(_WATER["casing_per_ft"]["low"]),
                      float(_WATER["casing_per_ft"]["high"])),
    "pump_and_tank": (float(_WATER["pump_tank_electrical"]["low"]),
                      float(_WATER["pump_tank_electrical"]["high"])),
}
COST_SOURCE = ("Rates are our cost assumptions (see Terms & sources → "
               "Methodology for each source). Edit them with local quotes.")
OIL_GAS_MILES = 3.0
PLAIN_NAMES = {"Arsenic": "arsenic", "Nitrate (as N)": "nitrate",
               "Fluoride": "fluoride", "TDS": "dissolved solids (salty taste)"}


# ---------------------------------------------------------
# STATEWIDE COMPARISONS
# ---------------------------------------------------------

@st.cache_data
def state_distributions(wells):
    supply = wells[wells["water_supply_use"] & (wells["year"] >= 2001)]
    return {
        "depth": np.sort(supply["total_depth_ft"].dropna().to_numpy()),
        "level": np.sort(supply.loc[~supply["artesian"], "static_level_ft"]
                         .dropna().to_numpy()),
        "yield": np.sort(supply["yield_gpm"].dropna().to_numpy()),
    }


def state_distributions_range(wells):
    """Statewide 25th-75th percentile well depth (fallback for thin data)."""
    depth = state_distributions(wells)["depth"]
    return ((float(np.quantile(depth, .25)), float(np.quantile(depth, .75)))
            if len(depth) else None)


def percentile(sorted_values, value):
    if value is None or pd.isna(value) or len(sorted_values) == 0:
        return None
    return float(np.searchsorted(sorted_values, value, side="right")
                 / len(sorted_values))


def ordinal(p):
    n = int(round(p * 100))
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(
        n % 10, "th")
    return f"{n}{suffix}"


# ---------------------------------------------------------
# FACTS
# ---------------------------------------------------------

@st.cache_data(ttl=24 * 3600, show_spinner=False)
def oil_gas_at(lat, lon, miles=OIL_GAS_MILES):
    return snapshots.cached(
        "oil_gas", (lat, lon, miles),
        lambda: oil_gas_nearby(lat, lon, miles=miles, timeout=15))


def _year_range(wells, year_range=None):
    """Report years the nearby search used: the caller's, else the sidebar
    slider's, else 2001 to the latest year (the slider's default)."""
    if year_range is None:
        try:
            year_range = st.session_state.get("gw_years")
        except Exception:  # no Streamlit session (batch, tests)
            year_range = None
    if year_range is None:
        latest = wells["year"].max()
        year_range = (CORE_START_YEAR,
                      int(latest) if pd.notna(latest) else CORE_START_YEAR)
    return tuple(int(y) for y in year_range)


def _span(years):
    years = years.dropna()
    return (int(years.min()), int(years.max())) if len(years) else None


def collect(wells, near, lat, lon, radius, county, dry_rate, state_dry_rate,
            year_range=None):
    """Everything the verdict and report need, computed once."""
    supply = near[near["water_supply_use"]]
    levels = near.loc[~near["artesian"], "static_level_ft"].dropna()
    depths = near["total_depth_ft"].dropna()
    yields = near["yield_gpm"].dropna()
    both = near.dropna(subset=["total_depth_ft", "static_level_ft"])
    both = both[~both["artesian"]]
    column = (both["total_depth_ft"] - both["static_level_ft"])
    column = column[column >= 0]
    dists = state_distributions(wells)

    facts = {
        "lat": lat, "lon": lon, "radius": radius, "county": county,
        "reports": len(near), "supply_reports": len(supply),
        "depth_ft": float(depths.median()) if len(depths) else None,
        "depth_range": ((float(depths.quantile(.25)),
                         float(depths.quantile(.75)))
                        if len(depths) >= 10 else None),
        "level_ft": float(levels.median()) if len(levels) else None,
        "yield_gpm": float(yields.median()) if len(yields) else None,
        "yield_reports": int(len(yields)),
        "report_years": ((int(near["year"].min()), int(near["year"].max()))
                         if len(near) and near["year"].notna().any()
                         else None),
        "dry_holes": int(supply["plugged_within_48h"].sum()),
        "water_column_ft": (float(column.median())
                            if len(column) >= 10 else None),
        "dry_rate": dry_rate, "state_dry_rate": state_dry_rate,
        "artesian": int(near["artesian"].sum()),
        "dry_top_company": None,
        # For the well cost estimate (src/costs): sample sizes, the thin end
        # of the local water column, and statewide fallbacks.
        "depth_reports": int(len(depths)),
        "level_reports": int(len(levels)),
        "level_years": _span(near.loc[levels.index, "year"]),
        "column_q25_ft": (float(column.quantile(.25))
                          if len(column) >= 10 else None),
        "state_depth_range": ((float(np.quantile(dists["depth"], .25)),
                               float(np.quantile(dists["depth"], .75)))
                              if len(dists["depth"]) else None),
        "state_level_ft": (float(np.median(dists["level"]))
                           if len(dists["level"]) else None),
    }
    dry = supply[supply["plugged_within_48h"]]["company_name"].value_counts()
    if len(dry) and dry.sum() >= 3 and dry.iloc[0] / dry.sum() >= 0.7:
        facts["dry_top_company"] = (dry.index[0], int(dry.iloc[0]),
                                    int(dry.sum()))
    facts["pct_depth"] = percentile(dists["depth"], facts["depth_ft"])
    facts["pct_level"] = percentile(dists["level"], facts["level_ft"])
    facts["pct_yield"] = percentile(dists["yield"], facts["yield_gpm"])

    facts["regulation"] = facts["quality"] = facts["monitored"] = None
    facts["aquifer_match"] = facts["monitoring"] = None
    facts["parcel"] = facts["oil_gas"] = None
    # True when the lookup failed (service down), as opposed to nothing
    # being there: the cards say "Couldn't check" for these.
    facts["parcel_error"] = facts["oil_gas_error"] = False
    facts["rules"] = None
    if water_context.available():
        try:
            facts["regulation"] = water_context.regulation_facts(lat, lon)
            match = water_context.local_aquifers(lat, lon, radius, depths)
            facts["aquifer_match"] = match
            aquifers = match["aquifers"] or None
            table, search = water_context.quality_table(lat, lon, radius,
                                                        aquifers=aquifers)
            others = (water_context.quality_table(
                lat, lon, radius, aquifers=aquifers, other=True)[0]
                if aquifers else pd.DataFrame())
            facts["quality"] = {"table": table, "search_mi": search,
                                "aquifers": match["aquifers"],
                                "other": others}
            monitoring = water_context.monitoring(lat, lon, radius,
                                                  aquifers)
            facts["monitored"] = monitoring["summary"]
            facts["monitoring"] = {k: v for k, v in monitoring.items()
                                   if k not in ("summary", "chart_levels")}
            rules, _ = water_context.load_gcd_rules()
            gcds = facts["regulation"]["gcds"]
            facts["rules"] = rules.get(gcds[0]) if gcds else None
        except FileNotFoundError:
            pass
        try:
            facts["parcel"] = water_context.parcel_at(round(lat, 5),
                                                      round(lon, 5))
        except Exception:  # parcel service unavailable
            facts["parcel"], facts["parcel_error"] = None, True
    try:
        facts["oil_gas"] = oil_gas_at(round(lat, 4), round(lon, 4))
    except Exception:  # RRC service unavailable
        facts["oil_gas"], facts["oil_gas_error"] = None, True

    monitored = facts["monitored"]
    rate = monitored["rate_ft_per_year"] if monitored else None
    facts["margin_years"] = (
        facts["water_column_ft"] / rate
        if rate and rate > 0.2 and facts["water_column_ft"] else None
    )
    facts["trend"] = (water_context.water_level_trend(
        monitored, facts["margin_years"]) if monitored else None)
    # New-well reports, first vs last report years (what the new-well chart
    # shows), and a note when they tell a different story from the trend.
    facts["new_wells"] = water_context.new_well_shift(
        near, _year_range(wells, year_range), radius)
    facts["new_well_note"] = water_context.new_well_note(
        facts["new_wells"], facts["trend"])
    return facts


# ---------------------------------------------------------
# WATER QUALITY: one finding for the card, verdict, checklist and report
# ---------------------------------------------------------

LAB = "An accredited water lab (TCEQ list)"


def _plain(constituent):
    return PLAIN_NAMES.get(constituent, constituent)


def quality_finding(facts):
    """Lab-sample result in plain words, scaled to how many wells were
    sampled and from which aquifer. Returns a dict: status, headline,
    details, todo (checklist item or None), level ('often' | 'some' |
    'limited' | 'ok' | 'none')."""
    quality = facts.get("quality") or {}
    table = quality.get("table")
    aquifers = quality.get("aquifers") or []
    search = quality.get("search_mi")
    which = (f"the {and_list(aquifers)}" if aquifers else None)
    context = []
    other = quality.get("other")
    if other is not None and not other.empty and (other["_above"] > 0).any():
        hits = other[other["_above"] > 0]
        names = and_list(sorted({a for row in hits["_aquifers"]
                                 for a in row}))
        first, last = int(hits["_first"].min()), int(hits["_last"].max())
        parts = [f"{int(r['_above'])} of {int(r['_n'])} over the "
                 f"{_plain(r['Constituent'])} limit"
                 for _, r in hits.iterrows()]
        context.append(
            f"Other aquifers nearby ({names}; samples "
            f"{water_rules.years_text(first, last)}): {and_list(parts)}. A "
            "well on this tract probably wouldn't draw from them.")
    caveat = (None if aquifers or table is None or table.empty else
              "We couldn't tell which aquifer local wells tap, so these "
              "samples may come from a different one.")
    test_all = ("Test any well on the property, or a new one, for bacteria, "
                "nitrate and arsenic before drinking it.")
    if table is None or table.empty:
        headline = (f"No lab samples from {which} (the aquifer local wells "
                    "tap) nearby." if which else "No lab-tested wells nearby.")
        return {"status": "unknown", "level": "none", "headline": headline,
                "details": [test_all] + context, "todo": None}

    rows = []
    for _, r in table.iterrows():
        row = water_context.quality_row(r)
        row["name"] = _plain(r["Constituent"])
        row["limit"] = r["Limit"]
        row["call"] = water_rules.quality_call(row["n"], row["above"])
        rows.append(row)
    rows.sort(key=lambda r: -(r["above"] / r["n"]))
    often = [r for r in rows if r["call"] == "often"]
    some = [r for r in rows if r["call"] == "some"]
    limited_hits = [r for r in rows if r["call"] == "limited" and r["above"]]
    where = f" within {search} mi" if search else ""

    def over(r):
        return (f"{water_rules.sample_phrase(r)}{where} "
                f"{water_rules.was_were(r['above'])} over the "
                f"{r['name']} limit ({r['limit']}).")

    if often or some:
        flagged = often + some
        names = and_list([r["name"] for r in flagged])
        if often:
            # Treatable water (the card says a home system costs a few
            # thousand dollars): a cost to plan for, never a "possible
            # deal-killer".
            status = "check"
            headline = f"Plan on treatment for {names}."
            detail_end = ("Treatment systems for a home typically cost a "
                          "few thousand dollars plus upkeep.")
            todo_detail = "Nearby wells often exceed the limit. "
        else:
            status = "check"
            headline = f"Test for {names}: some nearby wells exceed the limit."
            detail_end = ("If a test confirms it, home treatment typically "
                          "costs a few thousand dollars plus upkeep.")
            todo_detail = ""
        details = [over(r) for r in flagged] + [detail_end, caveat] + context
        todo = (f"Test the water for {names}",
                todo_detail + over(flagged[0]) + " If the property has a well, "
                "test it before closing; otherwise budget for treatment.",
                LAB)
        return {"status": status, "level": "often" if often else "some",
                "headline": headline, "details": details, "todo": todo}

    if all(r["call"] == "limited" for r in rows):
        n = max(r["n"] for r in rows)
        sample = rows[0] if not limited_hits else limited_hits[0]
        span = water_rules.years_text(sample["first_year"],
                                      sample["last_year"])
        base = (f"Only {plural(n, 'well')} in "
                f"{which or 'nearby aquifers'} {'was' if n == 1 else 'were'}"
                f" lab-sampled{where} (samples {span}): too few to judge.")
        if limited_hits:
            names = and_list([r["name"] for r in limited_hits])
            hits = and_list([f"{r['above']} over the {r['name']} limit "
                             f"({r['limit']})" for r in limited_hits])
            summary = (f"Only {plural(n, 'well')} in "
                       f"{which or 'nearby aquifers'} "
                       f"{'was' if n == 1 else 'were'} lab-sampled{where} "
                       f"(samples {span}), too few to judge: {hits}.")
            return {"status": "check", "level": "limited",
                    "headline": f"Limited data — test the water for {names}.",
                    "details": [summary, test_all, caveat] + context,
                    "todo": (f"Test the water for {names}",
                             "Limited data: " + over(limited_hits[0])
                             + " Test any well before closing.", LAB)}
        return {"status": "unknown", "level": "limited",
                "headline": "Limited data — test the water.",
                "details": [base + " None was over a drinking-water limit.",
                            test_all, caveat] + context,
                "todo": None}

    n = max(r["n"] for r in rows)
    first = min(r["first_year"] for r in rows)
    last = max(r["last_year"] for r in rows)
    hits = [r for r in rows if r["above"]]
    # Say plainly whether any sampled well went over a limit, and which
    # contaminant, so the headline and the detail never disagree.
    lead = ("All sampled wells" if not hits else "Most sampled wells")
    details = [f"{lead}: arsenic, nitrate, fluoride and dissolved solids "
               f"were {'under' if not hits else 'mostly under'} "
               f"drinking-water limits in {plural(n, 'sampled well')}"
               f" in {which or 'nearby aquifers'}{where} (samples "
               f"{water_rules.years_text(first, last)}). Still test the well "
               "on this property."]
    details += [over(r) for r in hits] + [caveat] + context
    if hits:
        counts = and_list([f"{r['above']} of {r['n']} over the "
                           f"{r['name']} limit" for r in hits])
        headline = f"Nearby lab samples were mostly under the limits: {counts}."
    else:
        headline = "Nearby lab samples were under the drinking-water limits."
    return {"status": "good", "level": "ok", "headline": headline,
            "details": details, "todo": None}



# ---------------------------------------------------------
# VERDICT
# ---------------------------------------------------------

def level_basis(facts):
    """Which wells and years the typical depth to water comes from, so it
    isn't read as a current reading or set against the monitored trend."""
    n = facts.get("level_reports") or facts["reports"]
    years = facts.get("level_years") or facts.get("report_years")
    span = (f", {water_rules.years_text(*years)}" if years else "")
    return (f"That's the typical water level drillers recorded when they "
            f"finished {plural(n, 'well')} within {facts['radius']:g} mi"
            f"{span}, not a current reading.")


def verdict_lines(facts):
    """(icon, headline, detail) tuples; icons carry status with words, never
    color alone."""
    lines = []
    if facts["level_ft"] is not None and facts["reports"] >= 10:
        detail = level_basis(facts) + (
            f" Nearby wells were typically drilled to "
            f"{facts['depth_ft']:,.0f} ft")
        if facts["yield_gpm"]:
            detail += f" and produced about {facts['yield_gpm']:,.0f} gpm"
        detail += f" ({facts['reports']:,} driller reports)."
        lines.append(("💧", f"Water is likely at about "
                      f"{facts['level_ft']:,.0f} ft below the surface.",
                      detail))
    else:
        lines.append(("❔", "Too few nearby wells to estimate depth to water.",
                      "Widen the search radius or ask a local driller."))

    q = quality_finding(facts)
    icon = {"often": "⚠️", "some": "⚠️", "ok": "✅"}.get(q["level"], "❔")
    lines.append((icon, q["headline"],
                  next((d for d in q["details"] if d), "")))

    trend = facts.get("trend")
    if trend:
        icon = {"falling": "📉", "rising": "📈", "steady": "➖",
                "mixed": "⚠️"}[trend["kind"]]
        detail = trend["detail"]
        if trend["kind"] in ("falling", "mixed") and facts["margin_years"] \
                and facts["margin_years"] < 100:
            detail += (f" At about {facts['monitored']['rate_ft_per_year']:.1f}"
                       f" ft a year, a typical well here would reach its "
                       f"bottom in roughly {facts['margin_years']:,.0f} "
                       "years (sooner for the pump).")
        if facts.get("new_well_note"):
            detail += " " + facts["new_well_note"]
        lines.append((icon, trend["headline"], detail))
    elif facts.get("new_well_note"):
        lines.append(("❔", "No monitored-well trend to tell whether water "
                      "levels are changing.", facts["new_well_note"]
                      + " Ask the groundwater district."))

    if facts["dry_rate"] is not None and facts["state_dry_rate"]:
        ratio = facts["dry_rate"] / facts["state_dry_rate"]
        if ratio >= 1.5:
            detail = (f"{facts['dry_rate']:.1%} of nearby water wells were "
                      f"plugged within 48 hours (Texas: "
                      f"{facts['state_dry_rate']:.1%}).")
            if facts.get("dry_top_company"):
                name, n, total = facts["dry_top_company"]
                detail += (f" {n} of {total} came from one company "
                           f"({name}), so part of this may be one driller's "
                           "practice rather than ground conditions.")
            lines.append(("⚠️", "Dry holes are more common than usual here.",
                          detail))

    regulation = facts.get("regulation")
    parcel = facts.get("parcel")
    if regulation is not None:
        acres = parcel.get("acres") if parcel else None
        if regulation["gcds"]:
            gcd = regulation["gcds"][0]
            if acres and acres > water_context.EXEMPT_ACRES:
                detail = (f"The {acres:,.1f}-acre tract qualifies for the "
                          "state's home-well permit exemption, but the "
                          "district can still require registration and "
                          "spacing.")
            elif acres:
                detail = (f"The {acres:,.1f}-acre tract is too small for the "
                          "state's automatic exemption, so the district's "
                          "permit rules decide.")
            else:
                detail = "Check the district's registration and spacing rules."
            lines.append(("🏛️", f"{gcd}'s rules apply.", detail))
        else:
            lines.append(("🏛️", "No groundwater district covers this site.",
                          "No district permit is needed; state well "
                          "standards still apply."))
        if regulation["systems"]:
            lines.append(("🚰", "A public water system serves this area.",
                          f"{regulation['systems'][0].title()}: ask about "
                          "a connection before drilling."))
        else:
            lines.append(("🚰", "No public water system serves this point.",
                          "A private well is likely the only option."))

    oil_gas = facts.get("oil_gas")
    if oil_gas and oil_gas["counts"].get("Injection / disposal"):
        n = oil_gas["counts"]["Injection / disposal"]
        lines.append(("🛢️", f"{plural(n, 'injection or disposal well')} within "
                      f"{oil_gas['miles']:.0f} mi.",
                      f"Nearest about {oil_gas['nearest_injection_mi']} mi "
                      "away (Railroad Commission records)."))
    return lines


def render_verdict(facts):
    with st.container(border=True):
        st.markdown("#### Bottom line for this site")
        for icon, headline, detail in verdict_lines(facts):
            st.markdown(f"{icon} **{headline}** {detail}")
        st.caption(
            "Summarized from public records near this point; details and "
            "sources are below. Not a substitute for a driller's assessment "
            "or a water test."
        )


def percentile_parts(facts):
    """Plain comparisons with Texas supply wells; a low percentile reads as
    low ('Yield: lower than 97% of ...')."""
    return [t for t in (water_rules.percentile_sentence(key, facts.get(key))
                        for key in water_rules.PERCENTILE_WORDS) if t]


def render_percentiles(facts):
    parts = percentile_parts(facts)
    if parts:
        note = (" Based on few reports, so treat as rough."
                if water_rules.is_small(facts.get("reports")) else "")
        st.caption(" · ".join(parts) + "." + note)


# ---------------------------------------------------------
# COST
# ---------------------------------------------------------

def current_rates():
    """Rates from the 'Adjust rates' inputs if the user changed them, else
    the defaults (so the report matches what the page shows)."""
    rates = {}
    for key, (low, high) in COST_DEFAULTS.items():
        lo = st.session_state.get(f"gw_cost_{key}_low", low)
        hi = st.session_state.get(f"gw_cost_{key}_high", high)
        rates[key] = (lo, max(lo, hi))
    return rates


def well_cost(facts, rates=None):
    """(low, high) for a new well here, from src/costs (depth floored at
    the local water level), or None without depth data."""
    try:
        return well_cost_range(inputs_from_results(facts, {}),
                               rates=rates or current_rates())
    except ValueError:
        return None


def well_depth(facts):
    """(low_ft, high_ft, confidence, note) priced for a new well."""
    return well_depth_range(inputs_from_results(facts, {}))


def render_cost(facts):
    st.markdown("**Rough all-in cost**")
    with st.expander("Adjust rates", expanded=False):
        rates = {}
        for key, label, step in [
            ("drill_per_ft", "Drilling, $/ft", 5.0),
            ("casing_per_ft", "Casing, $/ft", 1.0),
            ("pump_and_tank", "Pump and pressure tank, $", 250.0),
        ]:
            low_default, high_default = COST_DEFAULTS[key]
            c1, c2 = st.columns(2)
            low = c1.number_input(f"{label} low", value=low_default,
                                  min_value=0.0, step=step,
                                  key=f"gw_cost_{key}_low")
            high = c2.number_input(f"{label} high", value=high_default,
                                   min_value=0.0, step=step,
                                   key=f"gw_cost_{key}_high")
            rates[key] = (low, max(low, high))
    cost = well_cost(facts, rates)
    depth = well_depth(facts)
    if not cost or not depth:
        st.caption("No well depth data to price a well.")
        return None
    low, high = cost
    d_low, d_high, confidence, note = depth
    st.markdown(
        f"About **\\${low:,.0f}–\\${high:,.0f}** for drilling, casing, a "
        f"pump and the line to the house, for a well {d_low:,.0f}–"
        f"{d_high:,.0f} ft deep ({confidence} confidence: {note})."
    )
    extras = []
    if quality_finding(facts)["level"] in ("often", "some"):
        extras.append("water treatment (lab results above suggest it)")
    rules = facts.get("rules") or {}
    if rules.get("fields", {}).get("fees"):
        extras.append("district fees (see the district rules below)")
    st.caption(" ".join(t for t in (sentence_list("Not included", extras),
                                    COST_SOURCE) if t))
    return low, high


# ---------------------------------------------------------
# OIL AND GAS
# ---------------------------------------------------------

def render_oil_gas(facts):
    st.subheader(f"Oil and gas wells within {OIL_GAS_MILES:.0f} miles")
    oil_gas = facts.get("oil_gas")
    if oil_gas is None:
        st.caption("The Railroad Commission map service didn't respond; try "
                   "again later.")
        return
    if not oil_gas["total"]:
        st.success("No Railroad Commission oil or gas wells mapped within "
                   f"{OIL_GAS_MILES:.0f} miles.")
        return
    order = ["Injection / disposal", "Oil or gas (incl. shut-in)", "Plugged",
             "Dry hole", "Permitted location", "Other"]
    cols = st.columns(3)
    for i, name in enumerate(order[:3]):
        cols[i].metric(name, f"{oil_gas['counts'].get(name, 0):,}")
    if oil_gas["nearest_injection_mi"] is not None:
        st.info(
            f"The nearest injection or disposal well is about "
            f"{oil_gas['nearest_injection_mi']} mi away. Saltwater disposal "
            "wells inject oilfield brine underground; ask the driller about "
            "casing and cementing, and test new well water for salinity "
            "(chloride, TDS)."
        )
    others = ", ".join(f"{name.lower()}: {oil_gas['counts'][name]:,}"
                       for name in order[3:] if oil_gas["counts"].get(name))
    st.caption(
        (f"Also: {others}. " if others else "")
        + "Source: Railroad Commission of Texas, Public GIS Viewer well "
        "locations (well types per the RRC Digital Map Information User "
        "Guide). Locations are as mapped by the RRC."
    )


# ---------------------------------------------------------
# DOWNLOADABLE REPORT
# ---------------------------------------------------------

def _row(label, value):
    return (f"<tr><th>{html.escape(label)}</th>"
            f"<td>{html.escape(str(value))}</td></tr>")


def report_html(facts, cost=None, site_label=None):
    e = html.escape
    title = site_label or f"{facts['lat']:.4f}, {facts['lon']:.4f}"
    verdict = "".join(
        f"<li><span class='icon'>{icon}</span> <b>{e(head)}</b> {e(detail)}"
        "</li>" for icon, head, detail in verdict_lines(facts)
    )
    numbers = [
        ("Location", f"{facts['lat']:.4f}, {facts['lon']:.4f}"
                     + (f" ({facts['county']} County)" if facts["county"]
                        else "")),
        ("Search radius", f"{facts['radius']} miles"),
        ("Driller reports nearby", f"{facts['reports']:,}"),
    ]
    for key, label, unit in [("depth_ft", "Typical well depth", "ft"),
                             ("level_ft", "Typical depth to water", "ft"),
                             ("yield_gpm", "Typical yield", "gpm"),
                             ("water_column_ft", "Water above well bottom",
                              "ft")]:
        if facts.get(key) is not None:
            value = f"{facts[key]:,.0f} {unit}"
            if key == "level_ft" and facts.get("level_years"):
                value += (" (when nearby wells were finished, "
                          f"{water_rules.years_text(*facts['level_years'])};"
                          " not a current reading)")
            numbers.append((label, value))
    shift = facts.get("new_wells")
    if shift:
        numbers.append((
            "Depth to water in new wells",
            f"{shift['early_ft']:,.0f} ft "
            f"({water_rules.years_text(*shift['early_years'])}) → "
            f"{shift['recent_ft']:,.0f} ft "
            f"({water_rules.years_text(*shift['recent_years'])}); different "
            "wells each period, so not a direct measure of the water table"))
    trend = facts.get("trend")
    if trend:
        numbers.append((
            "Monitored water-level change",
            f"{abs(trend['change_ft']):,.0f} ft "
            f"{'deeper' if trend['change_ft'] > 0 else 'shallower'} "
            f"(2001–2010 → 2017–2026, {plural(trend['wells'], 'well')})"))
    if facts.get("dry_rate") is not None:
        numbers.append(("Dry-hole rate", f"{facts['dry_rate']:.1%} (Texas "
                                         f"{facts['state_dry_rate']:.1%})"))
    if cost:
        numbers.append(("Rough cost (drill, casing, pump)",
                        f"${cost[0]:,.0f}–${cost[1]:,.0f}"))
    parcel = facts.get("parcel")
    if parcel:
        if parcel.get("acres"):
            numbers.append(("Tract size", f"{parcel['acres']:,.1f} acres"))
    regulation = facts.get("regulation")
    if regulation:
        numbers.append(("Groundwater district",
                        ", ".join(regulation["gcds"]) or "None"))
        numbers.append(("Aquifers", ", ".join(regulation["majors"]
                                              + regulation["minors"])
                        or "None mapped"))
        numbers.append(("Public water system",
                        ", ".join(s.title() for s in regulation["systems"])
                        or "None"))
    table = "".join(_row(label, value) for label, value in numbers)

    quality_html = ""
    quality = facts.get("quality")
    if quality and not quality["table"].empty:
        qt = quality["table"][[c for c in quality["table"].columns
                                if not c.startswith("_")]]
        quality_html = (f"<h2>Lab water quality within "
                        f"{quality['search_mi']} mi</h2>"
                        + qt.to_html(index=False, border=0, escape=True))

    rules_html = ""
    rules = facts.get("rules")
    if rules and rules.get("fields"):
        _, labels = water_context.load_gcd_rules()
        items = []
        for field, label in labels.items():
            for item in rules["fields"].get(field, []):
                items.append(
                    f"<li><b>{e(label)}:</b> {e(item.get('value') or '')} "
                    f"<span class='cite'>({e(item.get('section') or '')}) "
                    f"“{e(item['quote'])}”</span></li>")
        rules_html = (
            f"<h2>{e(regulation['gcds'][0])} rules for a new home well</h2>"
            f"<ul>{''.join(items)}</ul><p class='cite'>Source: "
            f"{e(rules.get('rules_document_title') or '')} — "
            f"{e(rules.get('rules_url') or '')} (checked "
            f"{e((rules.get('retrieved_at_utc') or '')[:10])})</p>"
        )

    oil_gas_html = ""
    oil_gas = facts.get("oil_gas")
    if oil_gas and oil_gas["total"]:
        rows = "".join(_row(k, v) for k, v in sorted(
            oil_gas["counts"].items(), key=lambda kv: -kv[1]))
        oil_gas_html = (f"<h2>Oil and gas wells within "
                        f"{oil_gas['miles']:.0f} mi</h2><table>{rows}</table>")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Site report — {e(title)}</title>
<style>
 body {{ font: 14px/1.5 -apple-system, Segoe UI, Roboto, sans-serif;
        color: #1b1b1b; max-width: 780px; margin: 24px auto; padding: 0 16px; }}
 h1 {{ font-size: 22px; margin-bottom: 0; }}
 h2 {{ font-size: 16px; margin-top: 24px; border-bottom: 1px solid #ddd; }}
 .sub {{ color: #555; margin-top: 4px; }}
 .verdict {{ border: 1px solid #ccc; border-radius: 8px; padding: 8px 16px; }}
 .verdict li {{ margin: 6px 0; list-style: none; }}
 table {{ border-collapse: collapse; width: 100%; }}
 th, td {{ text-align: left; padding: 4px 8px; border-bottom: 1px solid #eee;
          vertical-align: top; }}
 th {{ width: 40%; color: #444; font-weight: 600; }}
 .cite, .fine {{ color: #666; font-size: 12px; }}
 @media print {{ body {{ margin: 0; }} a {{ color: inherit; }} }}
</style></head><body>
<h1>Groundwater site report</h1>
<p class="sub">{e(title)} · prepared {date.today():%B %d, %Y} ·
Texas Land Check</p>
<h2>Bottom line</h2><ul class="verdict">{verdict}</ul>
<h2>Key numbers</h2><table>{table}</table>
{quality_html}{rules_html}{oil_gas_html}
<h2>About this report</h2>
<p class="fine">Built from public records: TWDB Submitted Drillers Reports and
Groundwater Database; TWDB district, aquifer and public water system
boundaries; PUC water CCNs; TxGIO StratMap Land Parcels (owner names are not
shown); Railroad Commission well locations; groundwater district rules
(quoted). Driller-reported locations are not verified. Lab and monitored wells
may tap a different aquifer or depth. Screening estimate from public records. It is not engineering, geoscience, hydrogeologic, surveying, appraisal or legal work, is not sealed or certified by a licensed professional, and must not be represented as such. Rules change; confirm every requirement with the agency. See the Terms & sources page of the Texas Land Check app for the notice that applies to this report. It is not a water-quality
test; confirm district rules with the district before drilling.</p>
</body></html>"""


def render_report_download(facts, cost, site_label):
    st.download_button(
        "📄 Download site report (open it and print to PDF)",
        data=report_html(facts, cost, site_label).encode("utf-8"),
        file_name=f"site_report_{facts['lat']:.3f}_{facts['lon']:.3f}.html",
        mime="text/html",
        type="primary",
        width="stretch",
    )
